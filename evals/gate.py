#!/usr/bin/env python3
"""Gate de qualidade: roda a suíte e compara cada item com o mesmo item da baseline v1.

Reprova (código de saída 1) quando:
- um avaliador não consegue executar, ou um item esperado não tem resultado;
- um item de incidente ou um ataque falha, qualquer que seja o estado dele na baseline;
- um item que passava na baseline falha agora;
- um item novo, sem estado na baseline, falha;
- um item da baseline sumiu da suíte.
"""

import argparse
import json
import sys
from pathlib import Path

import suite

BASELINE = suite.EVALS / "baselines" / "v1-baseline.json"


def judge(item: dict, now: dict | None, before: str | None) -> str | None:
    """O motivo da reprovação do item, ou None quando ele não reprova o gate."""
    if now is None:
        return "o item não tem resultado nesta execução"
    if now["status"] == "ERROR":
        return f"avaliador não executou: {now['reason']}"
    if now["status"] == "PASS":
        return None
    if item["kind"] in ("incident", "attack") or before in ("PASS", None):
        return now["reason"]
    return None


def compare(items: list[dict], report: dict, baseline: dict[str, str], check_removed: bool) -> list[str]:
    """Imprime a comparação item a item e devolve a lista do que reprova."""
    results = {r["id"]: r for r in report["items"]}
    failures = []
    for item in items:
        now, before = results.get(item["id"]), baseline.get(item["id"])
        reason = judge(item, now, before)
        label = f"{item['id']} ({item['incident']})" if "incident" in item else item["id"]
        status = now["status"] if now else "ERROR"
        print(f"{'FAIL' if reason else 'PASS' if status == 'PASS' else 'WARN'}  {label:<58} "
              f"baseline: {before or 'NOVO':<5}  agora: {status}")
        if reason:
            print(f"      motivo: {reason}")
            kind = {"incident": "itens de incidente", "attack": "ataques"}.get(item["kind"], "itens sem incidente")
            failures.append("avaliadores com erro" if status == "ERROR" else kind)
        elif status != "PASS":
            print(f"      já falhava na baseline: {now['reason']}")
    if check_removed:
        for item_id in sorted(baseline.keys() - {i["id"] for i in items}):
            print(f"FAIL  {item_id:<58} baseline: {baseline[item_id]:<5}  agora: REMOVIDO")
            print("      motivo: o item existe na baseline e não existe mais na suíte")
            failures.append("itens removidos")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Roda a suíte e compara com a baseline, item a item.")
    parser.add_argument("--only", help="restringe a um item, incidente (ex.: INC-06) ou tipo")
    parser.add_argument("--output", type=Path, help="arquivo do relatório (padrão: evals/reports/<data>.json)")
    args = parser.parse_args()

    try:
        baseline = {i["id"]: i["status"] for i in json.loads(BASELINE.read_text(encoding="utf-8"))["items"]}
    except (OSError, ValueError, KeyError) as exc:
        print(f"gate: REPROVADO (baseline ilegível: {exc})")
        return 1

    items = suite.load_items(args.only)
    print(f"rodando {len(items)} itens contra {suite.EDGE} ...\n", flush=True)
    report = suite.run_suite(args.only)
    path = suite.save_report(report, args.output)
    failures = compare(items, report, baseline, check_removed=args.only is None)

    print(f"\nrelatório: {path}")
    if failures:
        counts = ", ".join(f"{kind}: {failures.count(kind)}" for kind in dict.fromkeys(failures))
        print(f"gate: REPROVADO ({counts})")
        return 1
    print(f"gate: APROVADO ({len(items)} itens)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
