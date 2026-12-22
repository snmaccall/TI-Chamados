"""Inicialização do servidor e comandos de gestão de usuários."""

from __future__ import annotations

import getpass
import logging
import signal
import sys
import threading
from typing import Any

import psycopg

from backend.config import HOST, PORT
from backend.database import DatabaseConfigError, close_pool, error_label, initialize
from backend.routes import CentroHTTPServer, Handler
from backend.services.usuarios import create_user, reset_password


def prompt_credentials() -> tuple[str, str]:
    """Solicita usuário e senha com confirmação no terminal."""
    username = input("Usuário: ").strip()
    first = getpass.getpass("Senha: ")
    if first != getpass.getpass("Confirme a senha: "):
        raise ValueError("As senhas não coincidem.")
    return username, first


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    try:
        initialize()
    except (DatabaseConfigError, psycopg.Error) as error:
        print(f"Não foi possível conectar ao banco: {error_label(error)}", file=sys.stderr)
        sys.exit(1)

    command = sys.argv[1] if len(sys.argv) > 1 else None
    commands = {
        "criar-usuario": (
            create_user,
            "Usuário criado.",
            "Não foi possível criar o usuário",
        ),
        "redefinir-senha": (
            reset_password,
            "Senha redefinida.",
            "Não foi possível redefinir a senha",
        ),
    }
    if command in commands:
        action, success_msg, error_prefix = commands[command]
        try:
            username, password = prompt_credentials()
            action(username, password)
            print(success_msg)
        except (ValueError, DatabaseConfigError, psycopg.Error) as error:
            print(f"{error_prefix}: {error_label(error)}", file=sys.stderr)
            sys.exit(1)
        finally:
            close_pool()
        return

    server = CentroHTTPServer((HOST, PORT), Handler)

    def _shutdown(_signum: int, _frame: Any) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    for sig in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
        if sig is not None:
            try:
                signal.signal(sig, _shutdown)
            except ValueError:
                pass

    print(f"Centro disponível em http://{HOST}:{PORT}", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        close_pool()


if __name__ == "__main__":
    main()
