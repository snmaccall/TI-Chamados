"""Leituras paginadas de chamados e conversa do protocolo selecionado."""

from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from . import anexos, paginas
from .filtros import TicketError, protocolo


_COLUMNS = '''id, owner, assignee, requester, department, title, category,
              priority, status, versao AS version, criado AS "createdAt"'''

# A busca é literal, inclusive para % e _. LPAD não deve truncar IDs longos.
_SEARCH = """(
    strpos(lower(title), lower(%(q)s)) > 0
    OR strpos(lower(requester), lower(%(q)s)) > 0
    OR strpos(lower(assignee), lower(%(q)s)) > 0
    OR strpos('#ch-' || lpad(CAST(id AS text), greatest(4, length(CAST(id AS text))), '0'),
              lower(%(q)s)) > 0
)"""


def pagina(db: Any, user: str, admin: bool, query: dict[str, Any]) -> dict[str, Any]:
    """Conta o escopo autorizado e consulta só a página efetiva no mesmo snapshot."""
    scope = "TRUE" if admin else "owner = %(user)s"
    history = query["view"] == "history"
    filters = []
    if admin and query["view"] != "events":
        filters.append("status IN ('Concluído', 'Cancelado')" if history else "status IN ('Aberto', 'Em andamento')")
    if query["status"]:
        filters.append("status = %(status)s")
    if query["category"]:
        filters.append("category = %(category)s")
    if query["q"]:
        filters.append(_SEARCH)
    if query.get("assignment") == "mine":
        filters.append("assignee = %(user)s")
    elif query.get("assignment") == "free":
        filters.append("assignee IS NULL")

    # Somente fragmentos SQL fixos entram nas consultas. Os valores são parâmetros.
    where = " AND ".join(filters) or "TRUE"
    params = {**query, "user": user}
    filtered = any((query["q"], query["status"], query["category"], query.get("assignment")))
    count_filtered = f", count(*) FILTER (WHERE {where}) AS matches" if filtered else ""
    with db.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"""SELECT count(*) AS total,
                       count(*) FILTER (WHERE status = 'Aberto') AS "open",
                       count(*) FILTER (WHERE status = 'Em andamento') AS progress,
                       count(*) FILTER (WHERE status = 'Concluído') AS done,
                       count(*) FILTER (WHERE status = 'Cancelado') AS canceled
                       {count_filtered}
                FROM chamados WHERE {scope}""",
            params,
        )
        stats = cur.fetchone()
        view_total = stats["total"]
        if admin and query["view"] != "events":
            view_total = stats["done"] + stats["canceled"] if history else stats["open"] + stats["progress"]
        total = stats.pop("matches", view_total)
        size = query["pageSize"]
        pages = max(1, (total + size - 1) // size)
        page = min(query["page"], pages)
        tickets = []
        if total:
            cur.execute(
                f"""SELECT {_COLUMNS}
                    FROM chamados WHERE {scope} AND {where}
                    ORDER BY id DESC LIMIT %(pageSize)s OFFSET %(offset)s""",
                {**params, "offset": (page - 1) * size},
            )
            tickets = list(cur)
            for ticket in tickets:
                ticket["id"] = protocolo(ticket["id"])

    return {
        "tickets": tickets,
        "stats": stats,
        "pagination": {
            "page": page,
            "pageSize": size,
            "pages": pages,
            "total": total,
            "viewTotal": view_total,
        },
    }


def _historico(cur, ticket, number, before):
    """Lê até uma página de cada fonte. O desempate segue paginas.eventos."""
    params = {"number": number, "limit": paginas.EVENT_SIZE}
    msg_where = change_where = ""
    if before:
        kind, value = before.split(":")
        params["cursor"] = int(value)
        if kind == "m":
            source = "mensagens WHERE chamado = %(number)s AND id = %(cursor)s"
            msg_where = "AND (m.criado, m.id) < (%(date)s, %(cursor)s)"
            change_where = "AND criado <= %(date)s"
        else:
            source = "eventos_chamado WHERE chamado = %(number)s AND versao = %(cursor)s"
            msg_where = "AND m.criado < %(date)s"
            change_where = "AND (criado, versao) < (%(date)s, %(cursor)s)"
        cur.execute(f"SELECT criado FROM {source}", params)
        anchor = cur.fetchone()
        if not anchor:
            raise TicketError(400, "Cursor de evento inválido.")
        params["date"] = anchor["criado"]
    else:
        # A contagem e o cursor de sincronização independem dos itens que estão na tela.
        cur.execute(
            """SELECT count(*) AS total, CAST(COALESCE(max(id), 0) AS text) AS latest
               FROM mensagens WHERE chamado = %(number)s""", params,
        )
        summary = cur.fetchone()
        count, first = 0, ticket["status"]
        if ticket["version"] > 1:
            cur.execute(
                """SELECT count(*) AS total,
                          (SELECT anterior FROM eventos_chamado WHERE chamado = %(number)s
                           ORDER BY versao LIMIT 1) AS initial
                   FROM eventos_chamado WHERE chamado = %(number)s""", params,
            )
            changes = cur.fetchone()
            count, first = changes["total"], changes["initial"]
        ticket["eventCount"] = 1 + summary["total"] + count
        ticket["lastMessage"] = summary["latest"]
        ticket["historyPartial"] = first != "Aberto" or count != ticket["version"] - 1

    cur.execute(
        f"""SELECT CAST(m.id AS text) AS id, m.autor AS author, m.criado AS "createdAt"
            FROM mensagens m WHERE m.chamado = %(number)s {msg_where}
            ORDER BY m.criado DESC, m.id DESC LIMIT %(limit)s""", params,
    )
    messages = list(cur)
    changes = []
    if ticket["version"] > 1:
        cur.execute(
            f"""SELECT versao AS version, autor AS author, anterior AS previous,
                       status, responsavel AS assignee, criado AS "createdAt",
                       responsavel_anterior AS "previousAssignee", motivo AS reason
                FROM eventos_chamado WHERE chamado = %(number)s {change_where}
                ORDER BY criado DESC, versao DESC LIMIT %(limit)s""", params,
        )
        changes = list(cur)
        for event in changes:
            if event["previous"] != event["status"]:
                event.pop("previousAssignee")
                if event["status"] != "Cancelado":
                    event.pop("reason")
    paginas.eventos(ticket, messages, changes)
    events = ticket["events"]
    opening = events[-1] if events[-1]["key"] == "opening" else None
    anexos.listar(cur, number, opening, [e for e in events if "id" in e], events_only=True)


def detalhe(
    db: Any, user: str, admin: bool, number: int, after: int, *,
    events_only: bool = False, before: str | None = None,
) -> dict[str, Any] | None:
    """Autoriza o protocolo antes de buscar qualquer página de mensagens ou eventos."""
    if events_only and not admin:
        return None
    description = "" if events_only or before else ", description"
    with db.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"""SELECT {_COLUMNS}{description}
                FROM chamados
                WHERE id = %(number)s AND (owner = %(user)s OR %(admin)s)""",
            {"number": number, "user": user, "admin": admin},
        )
        ticket = cur.fetchone()
        if ticket is None:
            return None
        ticket["id"] = protocolo(number)
        if events_only:
            _historico(cur, ticket, number, before)
            return ticket
        if ticket["status"] == "Cancelado" and not before:
            cur.execute(
                """SELECT autor AS author, motivo AS reason, criado AS "createdAt"
                   FROM eventos_chamado WHERE chamado = %(number)s AND versao = %(version)s
                   AND status = 'Cancelado'""",
                {"number": number, "version": ticket["version"]},
            )
            ticket["cancellation"] = cur.fetchone()
        # Buscar uma linha extra detecta a próxima página sem contar toda a conversa.
        order = "ASC" if after else "DESC"
        bound = "m.id < %(before)s" if before else "m.id > %(after)s"
        cur.execute(
            f"""SELECT CAST(m.id AS text) AS id, m.autor AS author, m.texto AS text,
                       m.criado AS "createdAt"
                FROM mensagens m WHERE m.chamado = %(number)s AND {bound}
                ORDER BY m.id {order} LIMIT %(limit)s""",
            {"number": number, "after": after, "before": int(before) if before else None,
             "limit": paginas.CHAT_SIZE + 1},
        )
        paginas.conversa(ticket, list(cur), after)
        opening = None if after or before else ticket
        anexos.listar(cur, number, opening, ticket["messages"])
        return ticket
