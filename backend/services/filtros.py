"""Parâmetros e validação das consultas de chamados."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qsl

CATEGORIES = (
    "Suporte técnico",
    "Equipamentos",
    "Acessos e sistemas",
    "Outros",
)
STATUSES = ("Aberto", "Em andamento", "Concluído")
MAX_BIGINT = (1 << 63) - 1


def protocolo(number: int) -> str:
    """Formata o identificador numérico do chamado como protocolo #CH-0001."""
    return f"#CH-{number:04d}"


class TicketError(Exception):
    """Erro de domínio com código HTTP associado."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def parse_protocolo(raw: Any) -> int:
    """Valida um protocolo #CH-NNNN e retorna o inteiro dentro da faixa bigint."""
    if not isinstance(raw, str):
        raise TicketError(400, "Protocolo inválido.")
    clean = raw.strip()
    if (
        not clean.startswith("#CH-")
        or len(clean) > 30
        or not clean[4:].isascii()
        or not clean[4:].isdigit()
    ):
        raise TicketError(400, "Protocolo inválido.")
    number = int(clean[4:])
    if not 1 <= number <= MAX_BIGINT:
        raise TicketError(400, "Protocolo inválido.")
    return number


def _number(value: str, minimum: int, maximum: int) -> int:
    if not (0 < len(value) <= 19 and value.isascii() and value.isdigit()):
        raise TicketError(400, "Parâmetro numérico inválido.")
    number = int(value)
    if not minimum <= number <= maximum:
        raise TicketError(400, "Parâmetro fora do intervalo permitido.")
    return number


def parametros(query: str) -> dict[str, Any]:
    """Decodifica parâmetros únicos, sem aceitar números negativos ou tamanhos livres."""
    try:
        pairs = parse_qsl(query, keep_blank_values=True, max_num_fields=12, errors="strict")
    except ValueError as error:
        raise TicketError(400, "Consulta inválida.") from error
    fields = dict(pairs)
    allowed = {"page", "pageSize", "view", "q", "category", "status",
               "detail", "after", "before", "listRevision", "noticeRevision", "assignment"}
    if len(fields) != len(pairs) or fields.keys() - allowed:
        raise TicketError(400, "Parâmetro desconhecido ou repetido.")

    view = fields.get("view", "active")
    before = fields.get("before")
    if before is not None:
        if "detail" not in fields or "after" in fields:
            raise TicketError(400, "Página anterior inválida.")
        if view == "events":
            kind, _, value = before.partition(":")
            if kind not in ("m", "s"):
                raise TicketError(400, "Cursor de evento inválido.")
            before = f"{kind}:{_number(value, 1, MAX_BIGINT)}"
        else:
            before = str(_number(before, 1, MAX_BIGINT))
    size = _number(fields.get("pageSize", "10"), 1, 50)
    category = fields.get("category", "")
    status = fields.get("status", "")
    assignment = fields.get("assignment", "")
    search = fields.get("q", "").strip()
    if (
        size not in (10, 25, 50) or view not in ("active", "history", "events")
        or (category and category not in CATEGORIES) or (status and status not in (*STATUSES, "Cancelado"))
        or assignment not in ("", "mine", "free") or (assignment and view != "active")
        or len(search) > 120 or "\x00" in search
        or ("after" in fields and "detail" not in fields)
        or any(len(fields.get(key, "")) > 40 for key in ("listRevision", "noticeRevision"))
    ):
        raise TicketError(400, "Filtros de chamados inválidos.")
    return {
        "view": view, "page": _number(fields.get("page", "1"), 1, 2147483647),
        "pageSize": size, "q": search, "status": status, "category": category,
        "assignment": assignment,
        "detail": parse_protocolo(fields["detail"]) if "detail" in fields else None,
        "after": _number(fields.get("after", "0"), 0, MAX_BIGINT),
        "before": before,
        "initialDetail": "after" not in fields,
        "listRevision": fields.get("listRevision", ""),
        "noticeRevision": fields.get("noticeRevision", ""),
    }
