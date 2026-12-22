"""Regras de negócio de chamados, mensagens e avisos."""

from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from . import anexos
from .filtros import CATEGORIES, MAX_BIGINT, STATUSES, TicketError, parse_protocolo, protocolo

PRIORITIES = ("Baixa", "Normal", "Alta")
MAX_NOTICE_BATCH = 100


def _version(data: dict[str, Any]) -> int:
    value = data.get("version")
    if type(value) is not int or not 1 <= value <= MAX_BIGINT:
        raise TicketError(400, "Versão inválida. Atualize a página e tente novamente.")
    return value


def _read_notices(db: Any, user: str, admin: bool, items: Any) -> None:
    """Confirma somente as revisões exibidas, sem afetar avisos posteriores."""
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_NOTICE_BATCH:
        raise TicketError(400, "Informe de 1 a 100 avisos.")
    numbers, types, versions = [], [], []
    for item in items:
        if not isinstance(item, dict) or item.get("type") not in ("opened", "accepted", "assigned"):
            raise TicketError(400, "Aviso inválido.")
        numbers.append(parse_protocolo(item.get("id")))
        types.append(item["type"])
        versions.append(_version(item))

    updated = db.execute(
        """UPDATE avisos AS a SET lido = true
           FROM unnest(%s::bigint[], %s::text[], %s::bigint[]) AS vistos(chamado, tipo, revisao)
           WHERE a.destinatario = %s AND NOT a.lido
             AND (a.tipo = 'accepted' OR %s)
             AND a.chamado = vistos.chamado
             AND a.tipo = vistos.tipo
             AND a.revisao = vistos.revisao""",
        (numbers, types, versions, user, admin),
    )
    if updated.rowcount:
        db.execute(
            """INSERT INTO painel_revisoes (escopo, leituras) VALUES (%s, 1)
               ON CONFLICT (escopo) DO UPDATE SET leituras = painel_revisoes.leituras + 1""",
            ("user:" + user,),
        )


def avisos(db: Any, user: str, admin: bool) -> list[dict[str, Any]]:
    """Os avisos são independentes da página e dos filtros escolhidos."""
    with db.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """SELECT c.id, c.title, c.requester, c.assignee,
                      a.tipo AS type, a.lido AS read, a.revisao AS version
               FROM avisos a
               JOIN chamados c ON c.id = a.chamado
               WHERE a.destinatario = %s
                 AND (c.owner = %s OR %s)
                 AND (a.tipo = 'accepted' OR %s)
               ORDER BY a.criado DESC, c.id DESC""",
            (user, user, admin, admin),
        )
        notices = list(cur)
        for notice in notices:
            notice["id"] = protocolo(notice["id"])

    return notices


def _changed(db: Any, owner: str | None) -> None:
    """Invalida somente os painéis da equipe e do titular na transação da escrita."""
    scopes = ["admin"]
    if owner:
        scopes.append("user:" + owner)
    db.execute(
        """INSERT INTO painel_revisoes (escopo, lista)
           SELECT escopo, 1 FROM unnest(%s::text[]) AS canais(escopo) ORDER BY escopo
           ON CONFLICT (escopo) DO UPDATE SET lista = painel_revisoes.lista + 1""",
        (scopes,),
    )


def _aviso_atribuicao(db, number, actor, target, version):
    db.execute(
        """DELETE FROM avisos WHERE chamado = %s AND
           (tipo = 'assigned' OR (tipo = 'opened' AND destinatario = %s))""", (number, target),
    )
    if target and target != actor:
        db.execute(
            """INSERT INTO avisos(chamado, destinatario, tipo, revisao)
               VALUES (%s, %s, 'assigned', %s)""", (number, target, version),
        )


def _atribuir(db, number, owner, actor, previous, target, reason):
    """Registra a troca na mesma transação, sem alterar o status."""
    (version,) = db.execute(
        """UPDATE chamados SET assignee = %s, versao = versao + 1
           WHERE id = %s RETURNING versao""", (target, number),
    ).fetchone()
    db.execute(
        """INSERT INTO eventos_chamado
               (chamado, versao, autor, anterior, status, responsavel_anterior, responsavel, motivo)
           SELECT id, versao, %s, status, status, %s, assignee, %s FROM chamados WHERE id = %s""",
        (actor, previous, reason, number),
    )
    _aviso_atribuicao(db, number, actor, target, version)
    _changed(db, owner)
    return {"version": version, "assignee": target}


def liberar_atendimentos(db, actor, target):
    """Uma conta que perdeu o cargo não deve reter a fila nem bloquear o aceite."""
    rows = db.execute(
        """SELECT id, owner FROM chamados WHERE assignee = %s AND status IN ('Aberto', 'Em andamento')
           ORDER BY id FOR UPDATE""", (target,),
    ).fetchall()
    for number, owner in rows:
        _atribuir(db, number, owner, actor, target, None, "O responsável deixou a equipe de TI.")


def text(data: dict[str, Any], key: str, limit: int) -> str:
    """Extrai e valida campo de texto obrigatório dentro do limite permitido."""
    value = data.get(key)
    if not isinstance(value, str):
        raise TicketError(400, "Campo inválido: " + key)
    cleaned = value.strip()
    if not 0 < len(cleaned) <= limit:
        raise TicketError(400, "Campo inválido: " + key)
    return cleaned


def atualizar(
    db: Any,
    user: str,
    admin: bool,
    path: str,
    data: dict[str, Any],
    images: tuple[anexos.Imagem, ...] = (),
) -> dict[str, Any]:
    """Executa operações de escrita de chamados, mensagens, status e avisos."""
    if "attachments" in data or "images" in data:
        raise TicketError(400, "Envie as imagens pelo campo de anexos.")
    if path == "/api/avisos/lidos":
        _read_notices(db, user, admin, data.get("items"))
        return {}

    if path == "/api/chamados":
        fields = [
            text(data, key, limit)
            for key, limit in (
                ("requester", 100),
                ("department", 100),
                ("title", 120),
                ("description", 2000),
                ("category", 100),
                ("priority", 20),
            )
        ]
        if fields[-2] not in CATEGORIES or fields[-1] not in PRIORITIES:
            raise TicketError(400, "Categoria ou prioridade inválida.")
        (number,) = db.execute(
            """INSERT INTO chamados(
                   owner, requester, department, title, description, category, priority
               )
               VALUES (%s, %s, %s, %s, %s, %s, %s)
               RETURNING id""",
            (user, *fields),
        ).fetchone()
        anexos.salvar(db, number, None, images)
        db.execute(
            """INSERT INTO avisos(chamado, destinatario, tipo)
               SELECT %s, nome, 'opened'
               FROM usuarios
               WHERE cargo = 'admin' AND nome <> %s""",
            (number, user),
        )
        _changed(db, user)
        return {"id": protocolo(number)}

    number = parse_protocolo(data.get("id"))
    if path in ("/api/atribuicao", "/api/chamados/cancelar"):
        reason = data.get("reason", "")
        if not isinstance(reason, str) or len(reason) > 300 or "\x00" in reason:
            raise TicketError(400, "Use até 300 caracteres para o motivo.")
        reason = reason.strip() or None
    if path == "/api/atribuicao":
        if not admin:
            raise TicketError(403, "Somente administradores podem atribuir chamados.")
        if "assignee" not in data:
            raise TicketError(400, "Escolha um técnico.")
        target = data["assignee"]
        if target is not None:
            target = text(data, "assignee", 100)
            # Trave o cargo antes do chamado, na mesma ordem usada pela alteração de cargo.
            if "\x00" in target or not db.execute(
                "SELECT 1 FROM usuarios WHERE nome = %s AND cargo = 'admin' FOR SHARE", (target,),
            ).fetchone():
                raise TicketError(400, "Escolha um administrador da TI disponível.")
    ticket = db.execute(
        """SELECT owner, status, title, versao, assignee
           FROM chamados
           WHERE id = %s AND (owner = %s OR %s)
           FOR UPDATE""",
        (number, user, admin),
    ).fetchone()
    if not ticket:
        raise TicketError(404, "Chamado não encontrado.")
    owner, previous, title, version, assignee = ticket
    if previous == "Cancelado":
        raise TicketError(409, "Este chamado foi cancelado e está disponível apenas para consulta.")

    if path == "/api/atribuicao":
        if _version(data) != version:
            raise TicketError(409, "O chamado foi alterado. Confira o responsável atual e tente novamente.")
        if previous == "Concluído":
            raise TicketError(409, "Reabra o chamado antes de atribuir um técnico.")
        if target == assignee:
            raise TicketError(400, "Escolha outro responsável.")
        if target is None and previous != "Aberto":
            raise TicketError(400, "Transfira o atendimento a outro técnico ou devolva o chamado à fila.")
        return _atribuir(db, number, owner, user, assignee, target, reason)

    if path == "/api/chamados/cancelar":
        if _version(data) != version:
            raise TicketError(409, "O chamado mudou. Revise os detalhes antes de cancelar.")
        if previous != "Aberto" and not (admin and previous == "Em andamento"):
            raise TicketError(409, "Você não pode cancelar o chamado no status atual.")
        db.execute(
            "UPDATE chamados SET status = 'Cancelado', versao = versao + 1 WHERE id = %s",
            (number,),
        )
        db.execute(
            """INSERT INTO eventos_chamado
                   (chamado, versao, autor, anterior, status, responsavel, motivo)
               SELECT id, versao, %s, %s, status, assignee, %s FROM chamados WHERE id = %s""",
            (user, previous, reason, number),
        )
        db.execute("DELETE FROM avisos WHERE chamado = %s", (number,))
        db.execute(
            """INSERT INTO logs (data, usuario, acao, detalhe)
               VALUES (now(), %s, 'Chamado cancelado', %s)""",
            (user, f"{protocolo(number)}: {title}"),
        )
        _changed(db, owner)
        return {"ok": True}

    if path == "/api/mensagens":
        value = data.get("text", "")
        message = "" if images and isinstance(value, str) and not value.strip() else text(data, "text", 2000)
        saved = db.execute(
            """INSERT INTO mensagens(chamado, autor, texto, criado)
               VALUES (%s, %s, %s, clock_timestamp()) RETURNING id""",
            (number, user, message),
        )
        if images:
            anexos.salvar(db, number, saved.fetchone()[0], images)
        return {}

    if path == "/api/status":
        if not admin:
            raise TicketError(403, "Somente administradores podem alterar o status.")
        status = data.get("status")
        if status not in STATUSES:
            raise TicketError(400, "Status inválido.")
        if _version(data) != version or previous != data.get("previous"):
            raise TicketError(
                409,
                "Outro atendimento já alterou o status. Atualize o chamado.",
            )
        if status == previous:
            return {}
        if previous == "Aberto" and assignee and assignee != user:
            raise TicketError(403, "Somente o técnico atribuído pode aceitar ou concluir este chamado. Transfira-o primeiro.")

        accepted = previous == "Aberto" and status == "Em andamento"
        if status == "Aberto":
            assignee = None
        elif accepted or assignee is None:
            assignee = user
        elif previous == "Concluído" and assignee != user:
            # O responsável histórico pode ter perdido o cargo desde a conclusão.
            if not db.execute(
                "SELECT 1 FROM usuarios WHERE nome = %s AND cargo = 'admin' FOR SHARE", (assignee,),
            ).fetchone():
                assignee = user

        # O FOR UPDATE protege a comparação e a gravação na mesma transação.
        new_version, instant = db.execute(
            """UPDATE chamados SET status = %s, assignee = %s, versao = versao + 1
               WHERE id = %s RETURNING versao, clock_timestamp()""",
            (status, assignee, number),
        ).fetchone()
        if status == "Aberto":
            db.execute(
                "DELETE FROM avisos WHERE chamado = %s AND tipo = 'accepted'",
                (number,),
            )
        elif accepted and owner and owner != user:
            db.execute(
                """INSERT INTO avisos(chamado, destinatario, tipo, revisao)
                   VALUES (%s, %s, 'accepted', %s)
                   ON CONFLICT (chamado, destinatario, tipo)
                   DO UPDATE SET lido = false, criado = now(), revisao = EXCLUDED.revisao""",
                (number, owner, new_version),
            )
        elif status == "Concluído":
            db.execute("DELETE FROM avisos WHERE chamado = %s", (number,))
        if previous == "Concluído" and status == "Em andamento" and assignee != user:
            _aviso_atribuicao(db, number, user, assignee, new_version)
        elif accepted or status == "Aberto":
            db.execute("DELETE FROM avisos WHERE chamado = %s AND tipo = 'assigned'", (number,))
        # A sessão identifica quem executou a ação, mesmo quando outro técnico é responsável.
        db.execute(
            """INSERT INTO eventos_chamado (chamado, versao, autor, anterior, status, responsavel, criado)
               SELECT id, %s, %s, %s, status, assignee, %s
               FROM chamados WHERE id = %s""",
            (new_version, user, previous, instant, number),
        )
        _changed(db, owner)
        return {}

    raise TicketError(404, "Rota não encontrada.")
