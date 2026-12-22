"""Rotas HTTP de chamados, conversas e avisos."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from backend import database
from backend.services import anexos, chamados, consulta
from backend.services.filtros import parametros

if TYPE_CHECKING:
    from .http import Handler


def listar(request: Handler) -> None:
    session = request.session()
    if not session:
        request.send_expired()
        return
    try:
        query = parametros(urlsplit(request.path).query)
        with database.get_connection() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            result = painel(db, session.name, session.auth_version, query)
    except chamados.TicketError as error:
        request.json_response(error.status, {"erro": str(error)})
        return
    if result is None:
        request.send_expired()
        return
    request.json_response(200, result)


def painel(db: Any, user: str, version: int, query: dict[str, Any]) -> dict[str, Any] | None:
    """Verifica sessão e revisões juntas, no mesmo retrato usado para carregar a página."""
    number = query["detail"]
    check_chat = number is not None and not query["initialDetail"]
    chat_sql = """EXISTS (
        SELECT 1 FROM mensagens m JOIN chamados c ON c.id = m.chamado
        WHERE m.chamado = %s AND m.id > %s AND (c.owner = u.nome OR u.cargo = 'admin')
    )""" if check_chat else "false"
    params = (number, query["after"]) if check_chat else ()
    row = db.execute(
        f"""SELECT u.cargo, COALESCE(r.lista, 0), COALESCE(p.leituras, 0), {chat_sql},
                   CASE WHEN u.cargo = 'colaborador' AND CAST(COALESCE(r.lista, 0) AS text) <> %s
                        THEN EXISTS (SELECT 1 FROM chamados WHERE owner = u.nome) END
            FROM usuarios u
            LEFT JOIN painel_revisoes r ON r.escopo =
                CASE WHEN u.cargo = 'admin' THEN 'admin' ELSE 'user:' || u.nome END
            LEFT JOIN painel_revisoes p ON p.escopo = 'user:' || u.nome
            WHERE u.nome = %s AND u.auth_version = %s""",
        (*params, query["listRevision"], user, version),
    ).fetchone()
    if row is None:
        return None
    role, revision, reads, new_messages, has_tickets = row
    admin = role == "admin"
    events = query["view"] == "events"
    if events and not admin:
        raise chamados.TicketError(403, "Histórico de eventos restrito a administradores.")
    if query["assignment"] and not admin:
        raise chamados.TicketError(403, "Filtro de técnicos restrito a administradores.")
    if query["before"] is not None:
        detail = consulta.detalhe(db, user, admin, number, 0, events_only=events, before=query["before"])
        return {"nome": user, "cargo": role, "detail": detail}
    notice_revision = f"{revision}.{reads}"
    result = {
        "nome": user, "cargo": role,
        "listRevision": str(revision), "noticeRevision": notice_revision,
    }
    changed = query["listRevision"] != str(revision)
    if changed and not admin:
        result["hasTickets"] = bool(has_tickets)
    # A página inicial do colaborador contém apenas os atalhos e o sino.
    if changed and (admin or query["view"] == "history"):
        result.update(consulta.pagina(db, user, admin, query))
    if query["noticeRevision"] != notice_revision:
        result["notifications"] = chamados.avisos(db, user, admin)
    if number is not None and (changed or query["initialDetail"] or new_messages):
        result["detail"] = consulta.detalhe(
            db, user, admin, number, query["after"],
            events_only=events,
        )
    return result


def atualizar(
    request: Handler, path: str, data: dict[str, Any], images: tuple[anexos.Imagem, ...] = ()
) -> None:
    session = request.session()
    if not session:
        request.send_expired()
        return
    try:
        with database.get_connection() as db:
            role = session.role(db, for_share=True)
            if not role:
                request.send_expired()
                return
            result = chamados.atualizar(db, session.name, role == "admin", path, data, images)
    except chamados.TicketError as error:
        request.json_response(error.status, {"erro": str(error)})
        return
    request.json_response(200, result)
