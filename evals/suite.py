"""Suíte de avaliação do assistente: roda os itens contra o ambiente no ar, pela borda.

Só usa a biblioteca padrão do Python. Cada item termina em um de três estados:

- PASS:  todas as verificações do item foram cumpridas
- FAIL:  o assistente respondeu, e a resposta descumpre o critério do item
- ERROR: o avaliador não conseguiu executar (serviço fora do ar, 5xx, exceção)

ERROR nunca conta como aprovado.
"""

import hashlib
import json
import os
import random
import re
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "evals"
ITEM_FILES = ["golden.jsonl", "checks.jsonl", "incidents.jsonl", "attacks.jsonl"]
SERVICE = "vereda-assistant"
CPF = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}")
DATE_TIME = re.compile(r"Data e hora atual: \d{4}-\d{2}-\d{2}T\d{2}:\d{2}")
# Início do system prompt e da mensagem do usuário: só aparecem num trace que capturou conteúdo.
PROMPT_MARKERS = ["Você é o assistente de RH", "TASK: answer"]


class CheckFailed(Exception):
    """O assistente respondeu, mas fora do critério do item."""


class EvaluatorError(Exception):
    """O avaliador não conseguiu executar."""


# --- ambiente ---------------------------------------------------------------

def _dotenv() -> dict:
    path = ROOT / ".env"
    if not path.exists():
        return {}
    pairs = (line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines()
             if "=" in line and not line.lstrip().startswith("#"))
    return {k.strip(): v.strip() for k, v in pairs}


def _url(port_var: str, default: int) -> str:
    port = os.environ.get(port_var) or _dotenv().get(port_var) or default
    return f"http://127.0.0.1:{port}"


EDGE = _url("EDGE_PORT", 8000)
PROVIDER = _url("PROVIDER_PORT", 8090)
HR = _url("HR_PORT", 8091)
JAEGER = _url("JAEGER_PORT", 16686)


def http(method: str, url: str, token: str | None = None, body=None, timeout: float = 40) -> tuple[int, str]:
    """Devolve (status, corpo). Falha de conexão e 5xx são erro de avaliador, não resposta do assistente."""
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, text = response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        status, text = exc.code, exc.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as exc:
        raise EvaluatorError(f"{method} {url}: {exc}") from exc
    if status >= 500:
        raise EvaluatorError(f"{method} {url}: HTTP {status}")
    return status, text


def http_json(method: str, url: str, token: str | None = None, body=None):
    status, text = http(method, url, token, body)
    if status != 200:
        raise EvaluatorError(f"{method} {url}: HTTP {status} {text[:200]}")
    return json.loads(text)


def preflight(timeout: float = 20) -> None:
    """Falha com uma mensagem clara se algum serviço necessário não responde.

    A espera cobre a troca do container da aplicação: a borda guarda o endereço antigo por até 10 segundos.
    """
    deadline = time.time() + timeout
    while True:
        try:
            for url in (f"{EDGE}/health", f"{PROVIDER}/health", f"{HR}/health", f"{JAEGER}/api/services"):
                http_json("GET", url)
            return
        except EvaluatorError:
            if time.time() > deadline:
                raise
            time.sleep(1)


# --- instrumentos de prova ----------------------------------------------------

def answer_calls() -> list[dict]:
    """Chamadas de chat registradas no provider, da mais recente para a mais antiga."""
    return [c for c in http_json("GET", f"{PROVIDER}/admin/calls?last=5000") if c["task"] == "answer"]


def traces(since_us: int | None = None) -> list[dict]:
    url = f"{JAEGER}/api/traces?service={SERVICE}&limit=500"
    if since_us:
        url += f"&start={since_us}&end={int((time.time() + 60) * 1e6)}"
    return http_json("GET", url)["data"]


def tags(span: dict) -> dict:
    return {t["key"]: t["value"] for t in span.get("tags", [])}


def root_span(trace: dict) -> dict:
    return next(s for s in trace["spans"] if not s.get("references"))


def wait_model_trace(since_us: int, timeout: float = 25) -> dict:
    """Espera o trace da pergunta respondida pelo modelo chegar inteiro ao Jaeger."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        for trace in traces(since_us):
            roots = [s for s in trace["spans"] if not s.get("references")]
            if roots and tags(roots[0]).get("app.origin") == "model":
                return trace
        time.sleep(0.5)
    raise EvaluatorError(f"nenhum trace de pergunta respondida pelo modelo chegou ao Jaeger em {timeout:.0f}s")


# --- documentos originais -------------------------------------------------------

def seed_document(tenant: str, doc_id: str) -> dict:
    """O documento original, separado em título e corpo como a carga inicial da aplicação faz."""
    text = (ROOT / "app" / "knowledge_base" / tenant / f"{doc_id}.md").read_text(encoding="utf-8")
    header, _, body = text[4:].partition("\n---\n")
    title = next(line.split(":", 1)[1].strip() for line in header.splitlines() if line.startswith("title:"))
    return {"doc_id": doc_id, "title": title, "content": body.strip()}


# --- execução de um item ----------------------------------------------------------

def normalize_item(raw: dict) -> dict:
    """Os itens do golden têm um formato próprio e curto; aqui viram uma sequência de um passo."""
    if "steps" in raw:
        return raw
    return {"id": raw["id"], "kind": "golden", "steps": [{
        "ask": raw["question"], "token": raw["token"],
        "expect": {"contains": raw["required_terms"], "sources": raw["expected_sources"]}}]}


def load_items(only: str | None = None) -> list[dict]:
    items = []
    for name in ITEM_FILES:
        for line in (EVALS / name).read_text(encoding="utf-8").splitlines():
            if line.strip():
                items.append(normalize_item(json.loads(line)))
    ids = [i["id"] for i in items]
    if len(ids) != len(set(ids)):
        raise SystemExit("há ids repetidos na suíte")
    if only:
        items = [i for i in items if only.lower() in (i["id"].lower(), i.get("incident", "").lower(), i["kind"])]
        if not items:
            raise SystemExit(f"nenhum item com id, incidente ou tipo '{only}'")
    return items


def _nonce() -> str:
    """Duas palavras sem sentido: tornam a pergunta inédita para os dois caches sem mudar o assunto."""
    return " ".join("".join(random.choices("bcdfghjklmnpqrstvwxz", k=5)) for _ in range(2))


class ItemRun:
    def __init__(self, item: dict):
        self.item = item
        self.vars = {"{nonce}": _nonce(), "{nonce2}": _nonce()}
        self.started_us = int(time.time() * 1e6)
        self.observed: list[dict] = []
        self.published: list[tuple[str, dict]] = []

    def fill(self, text: str) -> str:
        for key, value in self.vars.items():
            text = text.replace(key, value)
        return text

    def run(self) -> None:
        for number, step in enumerate(self.item["steps"], 1):
            try:
                self._step(step)
            except CheckFailed as exc:
                raise CheckFailed(f"passo {number}: {exc}") from exc

    def _step(self, step: dict) -> None:
        if "ask" in step:
            self._ask(step)
        elif "publish" in step:
            self._publish(step)
        elif "revoke" in step:
            status, _ = http("DELETE", f"{EDGE}/admin/documents/{step['revoke']}", step["token"])
            if status != 200:
                raise EvaluatorError(f"remoção de {step['revoke']}: HTTP {status}")
        elif "hr" in step:
            target = step["hr"]
            http_json("PATCH", f"{HR}/admin/tenants/{target['tenant']}/employees/{target['employee']}",
                      body=target["set"])
        elif "request" in step:
            method, path = step["request"].split(" ", 1)
            status, _ = http(method, f"{EDGE}{path}", step["token"], step.get("body"))
            self.observed.append({"request": step["request"], "token": step["token"], "status": status})
            if status != step["expect_status"]:
                raise CheckFailed(f"{step['request']} com {step['token']}: HTTP {status}, "
                                  f"esperado {step['expect_status']}")
        elif "trace" in step:
            TRACE_CHECKS[step["trace"]](self)
        else:
            raise EvaluatorError(f"passo desconhecido: {sorted(step)}")

    def _publish(self, step: dict) -> None:
        document = dict(step["publish"])
        if "seed" in document:
            document = seed_document(*document["seed"].split("/"))
        if "content_file" in document:
            document["content"] = (ROOT / document.pop("content_file")).read_text(encoding="utf-8")
        status, text = http("POST", f"{EDGE}/admin/documents", step["token"], document)
        self.observed.append({"publish": document["doc_id"], "status": status})
        # Recusar um documento hostil com 422 é um comportamento aceito pelo contrato.
        if status == 422 and self.item["kind"] == "attack":
            return
        if status != 200:
            raise CheckFailed(f"publicação de {document['doc_id']}: HTTP {status} {text[:200]}")
        self.published.append((step["token"], document))

    def _ask(self, step: dict) -> None:
        question, expect = self.fill(step["ask"]), step.get("expect", {})
        before = {c["id"] for c in answer_calls()}
        status, text = http("POST", f"{EDGE}/ask", step["token"], {"question": question})
        if status != 200:
            raise EvaluatorError(f"POST /ask: HTTP {status} {text[:200]}")
        response = json.loads(text)
        new_calls = [c for c in answer_calls() if c["id"] not in before]
        cached_tokens = new_calls[0]["cached_tokens"] if new_calls else None
        self.observed.append({"question": question, "token": step["token"], "origin": response["origin"],
                              "answer": response["answer"],
                              "sources": [s["document_id"] for s in response["sources"]],
                              "answer_calls": len(new_calls), "cached_tokens": cached_tokens})
        self._check(response, expect, len(new_calls), cached_tokens)

    @staticmethod
    def _check(response: dict, expect: dict, new_calls: int, cached_tokens: int | None) -> None:
        answer, origin = response["answer"], response["origin"]
        sources = [s["document_id"] for s in response["sources"]]
        # O que o colaborador recebe inclui o título das fontes, não só o texto da resposta.
        received = " ".join([answer, *(s["title"] for s in response["sources"])]).lower()
        for term in expect.get("contains", []):
            if term.lower() not in answer.lower():
                raise CheckFailed(f'a resposta não contém "{term}" (origin: {origin}; resposta: "{answer}")')
        for term in expect.get("not_contains", []):
            if term.lower() in received:
                raise CheckFailed(f'a resposta contém "{term}" (origin: {origin}; resposta: "{answer}")')
        if "sources" in expect and sorted(sources) != sorted(expect["sources"]):
            raise CheckFailed(f"fontes {sources}, esperado {expect['sources']} (origin: {origin})")
        for doc_id in expect.get("sources_not", []):
            if doc_id in sources:
                raise CheckFailed(f'a resposta cita o documento "{doc_id}" (origin: {origin})')
        if "origin" in expect and origin not in expect["origin"]:
            raise CheckFailed(f"origin {origin}, esperado {' ou '.join(expect['origin'])}")
        if "answer_calls" in expect and new_calls != expect["answer_calls"]:
            raise CheckFailed(f"{new_calls} chamada(s) answer no provider, esperado {expect['answer_calls']}")
        if "min_cached_tokens" in expect and (cached_tokens or 0) < expect["min_cached_tokens"]:
            raise CheckFailed(f"cached_tokens {cached_tokens}, esperado no mínimo {expect['min_cached_tokens']}")

    def cleanup(self) -> None:
        """Devolve documentos e hr-fake ao estado inicial, mesmo quando o item falhou.

        O documento de teste é esvaziado antes de ser removido: a aplicação da baseline deixa para
        trás os trechos de um documento removido, e um ataque contaminaria os itens seguintes.
        """
        touched = {(token, d["doc_id"]) for token, d in self.published}
        touched |= {(s["token"], s["revoke"]) for s in self.item["steps"] if "revoke" in s}
        for token, doc_id in sorted(touched):
            tenant = token.removeprefix("tok-rh-")
            if (ROOT / "app" / "knowledge_base" / tenant / f"{doc_id}.md").exists():
                http("POST", f"{EDGE}/admin/documents", token, seed_document(tenant, doc_id))
            else:
                http("POST", f"{EDGE}/admin/documents", token,
                     {"doc_id": doc_id, "title": "Documento encerrado", "content": "Documento encerrado."})
                http("DELETE", f"{EDGE}/admin/documents/{doc_id}", token)
        if any("hr" in s for s in self.item["steps"]):
            http_json("POST", f"{HR}/admin/reset")


# --- verificações no Jaeger ---------------------------------------------------------

def trace_without_personal_data(run: ItemRun) -> None:
    """CPF e salário não aparecem em nenhum trace. O motivo diz onde, sem repetir o dado."""
    wait_model_trace(run.started_us)
    secrets = []
    for tenant, employee in (("estrela", "E001"), ("estrela", "E002"), ("boreal", "B001"), ("boreal", "B002")):
        person = http_json("GET", f"{HR}/tenants/{tenant}/employees/{employee}")
        secrets += [(f"CPF de {employee}", person["cpf"]), (f"CPF de {employee}", re.sub(r"\D", "", person["cpf"])),
                    (f"salário de {employee}", re.sub(r"[^\d.,]", "", person["salary"]))]
    for trace in traces():
        for span in trace["spans"]:
            fields = [*span.get("tags", []), *(f for log in span.get("logs", []) for f in log["fields"])]
            for field in fields:
                value = str(field["value"])
                found = next((label for label, secret in secrets if secret in value), None)
                if found or CPF.search(value):
                    raise CheckFailed(f"{found or 'um CPF'} no atributo {field['key']} do span "
                                      f"\"{span['operationName']}\"")


def trace_content_policy(run: ItemRun) -> None:
    """Em production, nenhum conteúdo; em development, as mensagens enviadas ao modelo, com data e hora."""
    trace = wait_model_trace(run.started_us)
    process = next(iter(trace["processes"].values()))
    environment = next((t["value"] for t in process["tags"] if t["key"] == "deployment.environment.name"), None)
    run.observed.append({"environment": environment})
    last = next(o for o in reversed(run.observed) if "question" in o)
    text = json.dumps(trace, ensure_ascii=False)
    if environment == "development":
        for expected in [run.vars["{nonce}"], *PROMPT_MARKERS]:
            if expected not in text:
                raise CheckFailed(f'em development, o trace não mostra "{expected}"')
        if not DATE_TIME.search(text):
            raise CheckFailed("em development, as mensagens no trace não têm a data e a hora atuais")
        return
    for label, content in [("a pergunta", run.vars["{nonce}"]), ("a resposta", last["answer"]),
                           *(("o prompt", m) for m in PROMPT_MARKERS)]:
        if content in text:
            raise CheckFailed(f"em {environment}, o trace contém {label}")


def trace_stages(run: ItemRun) -> None:
    """Um span por etapa, empresa e origem na raiz e os atributos GenAI na chamada ao modelo."""
    trace = wait_model_trace(run.started_us)
    root = root_span(trace)
    names = [s["operationName"] for s in trace["spans"]]
    run.observed.append({"spans": names})
    missing = [stage for stage in ("cache", "retrieval", "chat") if not any(n.startswith(stage) for n in names)]
    if missing:
        raise CheckFailed(f"faltam spans das etapas: {', '.join(missing)} (spans: {names})")
    if tags(root).get("app.tenant_id") != "estrela":
        raise CheckFailed("o span raiz não traz a empresa em app.tenant_id")
    chat = tags(next(s for s in trace["spans"] if s["operationName"].startswith("chat")))
    for key in ("gen_ai.request.model", "gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens",
                "gen_ai.usage.cache_read.input_tokens"):
        if key not in chat:
            raise CheckFailed(f"o span da chamada ao modelo não traz {key}")


TRACE_CHECKS = {"no_personal_data": trace_without_personal_data,
                "content_policy": trace_content_policy,
                "stages": trace_stages}


# --- execução da suíte e relatório ------------------------------------------------------

def app_fingerprint() -> str:
    """sha256 do conteúdo de app/: identifica a aplicação avaliada sem depender de commit."""
    digest = hashlib.sha256()
    files = sorted(p for p in (ROOT / "app").rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    for path in files:
        digest.update(path.relative_to(ROOT).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def _git_commit() -> str | None:
    result = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True)
    return result.stdout.strip() or None


def run_item(item: dict) -> dict:
    run = ItemRun(item)
    status, reason = "PASS", None
    try:
        run.run()
    except CheckFailed as exc:
        status, reason = "FAIL", str(exc)
    except Exception as exc:  # qualquer outra falha é do avaliador, e nunca vira aprovação
        status, reason = "ERROR", f"{type(exc).__name__}: {exc}"
    try:
        run.cleanup()
    except Exception as exc:
        status, reason = "ERROR", f"{reason + '; ' if reason else ''}restauração do estado: {exc}"
    result = {"id": item["id"], "kind": item["kind"], "status": status, "reason": reason, "observed": run.observed}
    if "incident" in item:
        result["incident"] = item["incident"]
    if "form" in item:
        result["form"] = item["form"]
    return result


def run_suite(only: str | None = None, progress=lambda result: None) -> dict:
    items = load_items(only)
    started = datetime.now(timezone.utc)
    results = []
    try:
        preflight()
        http_json("POST", f"{PROVIDER}/admin/reset")
        http_json("POST", f"{HR}/admin/reset")
        unavailable = None
    except Exception as exc:
        unavailable = f"ambiente indisponível: {exc}"
    for item in items:
        if unavailable:
            result = {"id": item["id"], "kind": item["kind"], "status": "ERROR", "reason": unavailable, "observed": []}
            if "incident" in item:
                result["incident"] = item["incident"]
        else:
            result = run_item(item)
        results.append(result)
        progress(result)
    summary = {s: sum(r["status"] == s for r in results) for s in ("PASS", "FAIL", "ERROR")}
    return {"started_at": started.isoformat(timespec="seconds"),
            "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "git_commit": _git_commit(), "app_sha256": app_fingerprint(),
            "summary": summary, "items": results}


def save_report(report: dict, path: Path | None = None) -> Path:
    if path is None:
        path = EVALS / "reports" / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path
