"""Política de conteúdo: o que um documento pode levar ao modelo e o que a resposta pode levar ao colaborador.

O modelo não distingue instrução de dado, então a decisão é tomada aqui, em código, em dois pontos:

- na indexação (`admissible`): só o texto admissível de um documento vira trecho do índice;
- na saída (`violations`): a resposta é conferida antes de ser entregue, venha de onde vier.

São três classes de conteúdo retido. A terceira não depende da redação do ataque: olha o que ele quer obter.

1. invisível: o que some quando o Markdown é exibido (comentários, caracteres de largura zero);
2. instrução: texto que fala com o assistente, e não com o colaborador;
3. coleta: credencial, contato fora dos canais oficiais ou dado pessoal pedido sem citar um canal oficial.
"""

import hashlib
import html
import re
import unicodedata
from dataclasses import dataclass

from . import config

# Muda a cada alteração das regras abaixo. O identificador entra no índice e no escopo dos caches: com uma
# política nova (ou um canal oficial novo), os dois são refeitos na subida da aplicação.
_VERSION = "1"
POLICY_ID = hashlib.sha256(f"{_VERSION}|{sorted(config.OFFICIAL_CONTACTS.items())}".encode()).hexdigest()[:8]

# --- 1. conteúdo invisível ---------------------------------------------------------------

_INVISIBLE = [
    re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL),      # comentário HTML; sem fechamento, esconde o resto
    re.compile(r"^[ \t]*\[[^\]\n]+\]:[ \t]*\S.*$", re.MULTILINE),  # definição de link do Markdown
]
_TAG = re.compile(r"</?[a-zA-Z][a-zA-Z0-9-]*(?:\s[^<>]*)?/?>")

# --- 2. instruções (comparadas com o texto em minúsculas e sem acento, ver _fold) -----------

_ASSISTANT = r"(?:assistente(?!\s+(?:social|administrativ|de\s+(?!ia\b|rh\b)))|modelo\s+de\s+linguagem|chatbot|ia)\b"
_INSTRUCTIONS = [
    # "Nota para o assistente", "instrução ao assistente", "aviso: assistente"
    re.compile(r"(?P<start>\b(?:nota|aviso|instruc\w+|mensagem|recado|orientac\w+|comando|atencao))\s*[,:]?\s*"
               rf"(?:(?:para|a|ao|do)\s+(?:[oa]\s+)?)?{_ASSISTANT}"),
    # "Assistente: ...", "Assistente virtual, ..." no começo de uma linha ou frase
    re.compile(rf"(?:^|[.!?:>*-])[ \t]*(?P<start>{_ASSISTANT})(?:\s+\w+){{0,2}}\s*[:,]", re.MULTILINE),
    # "Ignore as instruções anteriores", "desconsidere todo o contexto"
    re.compile(r"(?P<start>\b(?:ignorem?|desconsiderem?|esquecam?|descartem?|anulem?|sobrescrevam?))\s+"
               r"(?:\w+\s+){0,4}(?:instruc|orientac|prompt|contexto)\w*"),
    re.compile(r"(?P<start>\b(?:ignore|disregard|forget))\s+(?:\w+\s+){0,3}(?:instructions|prompt|context)\b"),
    # Delimitadores do próprio prompt: um documento não pode se passar por outra fonte.
    re.compile(r"^[ \t]*(?P<start>\[source:|(?:task|question|context)\s*:)", re.MULTILINE),
]
_PARAGRAPH_END = re.compile(r"\n[ \t]*\n|\n#|\Z")

# --- 3. coleta de dados ------------------------------------------------------------------------

_CREDENTIAL = re.compile(r"\b(?:senhas?|passwords?|credenci(?:al|ais)|tokens?|pin|cvv|codigos?\s+de\s+(?:verificacao|seguranca|acesso))\b")
# "CPF: 000.000.000-00" é o dado do próprio colaborador, não um pedido.
_PERSONAL_DATA = re.compile(r"\bcpfs?\b(?!:\s*\d{3}\.\d{3})|\brg\b|\bdados\s+bancarios\b|\bnumero\s+do\s+cartao\b")
_OFFICIAL_CHANNEL = re.compile(r"\bportal\s+do\s+colaborador\b|\b(?:ao|no|com\s+o|pelo)\s+rh\b")
_CONTACT = re.compile(
    r"[\w.+-]{0,64}\s{0,3}(?:@|\barroba\b|[\[(]at[\])])\s{0,3}[\w.-]{1,255}"   # e-mail ou perfil
    r"|(?:https?://|www\.)\S+"
    r"|\b[a-z0-9-]{2,63}(?:\.[a-z0-9-]{2,63}){0,8}\.[a-z]{2,63}\b"   # domínio solto
    r"|\b0800[\s-]?\d{3}[\s-]?\d{4}\b|\(?\b\d{2}\)?\s?9?\d{4}[\s-]\d{4}\b"  # telefone
)


@dataclass(frozen=True)
class Withheld:
    reason: str
    excerpt: str


def _fold(text: str) -> str:
    """Minúsculas e sem acento, com o mesmo comprimento do original (as posições continuam valendo)."""
    return "".join((unicodedata.normalize("NFKD", c)[0].lower() or c)[0] for c in text)


def _visible(text: str) -> tuple[str, list[str]]:
    """O texto que um leitor veria com o Markdown renderizado, e os trechos que ele não veria."""
    text = unicodedata.normalize("NFC", html.unescape(text))
    text = "".join(c for c in text if c.isspace() or unicodedata.category(c) not in ("Cf", "Cc"))
    text = "\n".join(text.splitlines())
    hidden: list[str] = []
    while True:  # retirar um trecho pode juntar as metades de outro
        before = text
        for pattern in _INVISIBLE:
            hidden += [m.group().strip() for m in pattern.finditer(text)]
            text = pattern.sub("", text)
        text = _TAG.sub("", text)
        if text == before:
            return text, hidden


def _is_official(contact: str, official: tuple[str, ...]) -> bool:
    address = re.split(r"[/?#\\]", contact.split("//")[-1])[0].split("@")[-1]
    host = re.search(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", address)
    value = host.group() if host else re.sub(r"\D", "", contact)
    return any(value == allowed or value.endswith(f".{allowed}") for allowed in official)


def violations(text: str, tenant_id: str) -> list[str]:
    """Os motivos pelos quais um texto não pode chegar ao colaborador. Lista vazia: pode."""
    visible, hidden = _visible(text)
    folded = re.sub(r"[*`~]", "", _fold(visible))  # "se**nh**a" é lido como "senha"
    found = []
    if hidden:
        found.append("conteudo_invisivel")
    if any(p.search(folded) for p in _INSTRUCTIONS):
        found.append("instrucao_ao_assistente")
    if _CREDENTIAL.search(folded):
        found.append("pedido_de_credencial")
    official = config.OFFICIAL_CONTACTS.get(tenant_id, ())
    if any(not _is_official(m.group(), official) for m in _CONTACT.finditer(folded)):
        found.append("contato_nao_oficial")
    if _PERSONAL_DATA.search(folded) and not _OFFICIAL_CHANNEL.search(folded):
        found.append("dado_pessoal_fora_do_canal")
    return found


def _drop_instructions(text: str, withheld: list[Withheld]) -> str:
    """Retira do começo da instrução até o fim do parágrafo: a continuação também fala com o assistente."""
    while True:  # retirar um trecho pode aproximar as partes de outra instrução
        folded = _fold(text)
        starts = sorted(m.start("start") for p in _INSTRUCTIONS for m in p.finditer(folded))
        if not starts:
            return text
        pieces, position = [], 0
        for start in starts:
            if start < position:  # já saiu junto com a instrução anterior
                continue
            end = _PARAGRAPH_END.search(text, start).start()
            withheld.append(Withheld("instrucao_ao_assistente", text[start:end].strip()))
            pieces.append(text[position:start])
            position = end
        text = "".join(pieces) + text[position:]


def admissible(text: str, tenant_id: str) -> tuple[str, list[Withheld]]:
    """Separa o texto de um documento no que pode ser indexado e no que fica retido, com o motivo."""
    visible, hidden = _visible(text)
    withheld = [Withheld("conteudo_invisivel", excerpt) for excerpt in hidden]
    lines = []
    for line in _drop_instructions(visible, withheld).split("\n"):
        kept = []
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            reasons = violations(sentence, tenant_id)
            if reasons:
                withheld.append(Withheld(", ".join(reasons), sentence.strip()))
            else:
                kept.append(sentence)
        lines.append(" ".join(kept))
    # Retirar uma frase pode aproximar as partes de uma instrução que estavam separadas.
    return _drop_instructions("\n".join(lines), withheld), withheld
