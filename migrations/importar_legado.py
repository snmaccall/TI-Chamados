"""Importação única para um banco Centro vazio; não altera as origens."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from typing import Any

import psycopg
from psycopg import sql

from backend.database import DatabaseConfigError, connect, error_label, initialize
from backend.services.chamados import TicketError, parse_protocolo


def _validar_exportacao(browser: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if not isinstance(browser, dict):
        raise ValueError("Arquivo de exportação inválido: esperado objeto JSON.")
    tickets = browser.get("tickets")
    notifications = browser.get("notifications")
    if not isinstance(tickets, list) or not isinstance(notifications, list):
        raise ValueError(
            "Arquivo de exportação inválido: informe listas 'tickets' e 'notifications'."
        )
    return tickets, notifications


def importar(db: Any, origem: sqlite3.Connection, browser: dict[str, Any]) -> str:
    """Importa usuários, logs, chamados, mensagens e avisos em transação única."""
    tickets, notifications = _validar_exportacao(browser)
    usuarios = list(
        origem.execute("SELECT nome, salt, senha, cargo FROM usuarios ORDER BY nome")
    )
    logs = list(
        origem.execute("SELECT id, data, usuario, acao, detalhe FROM logs ORDER BY id")
    )
    fingerprint = hashlib.sha256()
    for row in usuarios + logs:
        fingerprint.update(repr(row).encode("utf-8"))
    fingerprint.update(json.dumps(browser, sort_keys=True).encode("utf-8"))
    chave = fingerprint.hexdigest()

    db.execute("LOCK TABLE usuarios, logs, chamados, importacoes IN EXCLUSIVE MODE")
    if db.execute("SELECT 1 FROM importacoes WHERE origem = %s", (chave,)).fetchone():
        return "Esta cópia já foi importada."
    if db.execute(
        "SELECT EXISTS(SELECT FROM usuarios) "
        "OR EXISTS(SELECT FROM chamados) "
        "OR EXISTS(SELECT FROM logs)"
    ).fetchone()[0]:
        raise ValueError("Use uma base ou branch vazia. Nenhum dado foi sobrescrito.")

    with db.cursor() as cur:
        if usuarios:
            cur.executemany(
                "INSERT INTO usuarios(nome, salt, senha, cargo) VALUES (%s, %s, %s, %s)",
                usuarios,
            )
        if logs:
            cur.executemany(
                "INSERT INTO logs(id, data, usuario, acao, detalhe) "
                "VALUES (%s, %s, %s, %s, %s)",
                logs,
            )

    nomes = {u[0] for u in usuarios}
    admins = {u[0] for u in usuarios if u[3] == "admin"}
    donos: dict[str, tuple[int, str | None, str]] = {}

    for ticket in tickets:
        if not isinstance(ticket, dict):
            raise ValueError("Chamado inválido no arquivo de origem.")
        raw = ticket.get("id")
        try:
            numero = parse_protocolo(raw)
        except TicketError as error:
            raise ValueError("Protocolo inválido no arquivo de origem.") from error
        dono = ticket.get("owner") if ticket.get("owner") in nomes else None
        donos[raw] = (numero, dono, ticket["status"])
        db.execute(
            """INSERT INTO chamados(
                   id, owner, requester, department, title, description,
                   category, priority, status, criado
               )
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (
                numero,
                dono,
                ticket["requester"],
                ticket["department"],
                ticket["title"],
                ticket["description"],
                ticket["category"],
                ticket["priority"],
                ticket["status"],
                ticket["createdAt"],
            ),
        )
        for message in ticket.get("messages", []):
            db.execute(
                "INSERT INTO mensagens(chamado, autor, texto, criado) "
                "VALUES (%s, %s, %s, %s)",
                (numero, message["author"], message["text"], message["createdAt"]),
            )

    for notice in reversed(notifications):
        if not isinstance(notice, dict) or notice.get("id") not in donos:
            continue
        numero, dono, status = donos[notice["id"]]
        if status == "Concluído":
            continue
        tipo = notice.get("type", "opened")
        if tipo not in ("opened", "accepted"):
            continue
        recipients = (
            ({dono} if dono else set()) if tipo == "accepted" else admins - {dono}
        )
        for nome in recipients:
            db.execute(
                """INSERT INTO avisos(chamado, destinatario, tipo, lido)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT DO NOTHING""",
                (numero, nome, tipo, bool(notice.get("read", False))),
            )

    for table in ("logs", "chamados"):
        db.execute(
            sql.SQL(
                "SELECT setval(pg_get_serial_sequence(%s, 'id'), "
                "COALESCE(max(id), 1), count(*) > 0) FROM {}"
            ).format(sql.Identifier(table)),
            (table,),
        )

    db.execute("INSERT INTO importacoes VALUES (%s)", (chave,))
    return f"Importados: {len(usuarios)} usuários, {len(logs)} logs e {len(donos)} chamados."


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sqlite", type=Path, help="Caminho para o banco SQLite legado.")
    parser.add_argument(
        "exportacao", type=Path, help="Caminho para o JSON exportado do navegador."
    )
    args = parser.parse_args()

    try:
        if not args.sqlite.is_file():
            raise ValueError(f"Arquivo SQLite não encontrado: {args.sqlite}")
        if not args.exportacao.is_file():
            raise ValueError(f"Arquivo de exportação não encontrado: {args.exportacao}")
        browser = json.loads(args.exportacao.read_text(encoding="utf-8-sig"))
        initialize()
        with (
            sqlite3.connect(args.sqlite.resolve().as_uri() + "?mode=ro", uri=True) as origem,
            connect() as destino,
        ):
            result = importar(destino, origem, browser)
        print(result)
    except (
        OSError,
        ValueError,
        KeyError,
        json.JSONDecodeError,
        sqlite3.Error,
        DatabaseConfigError,
        psycopg.Error,
    ) as error:
        print(f"Não foi possível concluir a importação: {error_label(error)}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
