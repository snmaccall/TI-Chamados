"""Administração de credenciais e registro de eventos de usuário."""

from __future__ import annotations

from datetime import datetime, timezone
import secrets
from typing import Any

from backend import auth, database


def audit(db: Any, user: str, action: str, detail: str = "") -> None:
    """Registra evento de auditoria na tabela logs."""
    db.execute(
        "INSERT INTO logs (data, usuario, acao, detalhe) VALUES (%s, %s, %s, %s)",
        (datetime.now(timezone.utc).isoformat(), user, action, detail),
    )


def create_user(
    name: str,
    password: str,
    role: str = "colaborador",
    actor: str = "terminal",
) -> str:
    """Cria um usuário com hash PBKDF2 e registra auditoria."""
    clean_name = auth.validate_credentials(name, password)
    if role not in ("admin", "colaborador"):
        raise ValueError("Cargo inválido.")
    salt = secrets.token_bytes(16)
    hashed = auth.password_hash(password, salt)
    with database.get_connection() as db:
        effective_role = role
        if (
            actor == "terminal"
            and clean_name == "admin"
            and not db.execute(
                "SELECT 1 FROM usuarios WHERE cargo = 'admin'"
            ).fetchone()
        ):
            effective_role = "admin"
        db.execute(
            "INSERT INTO usuarios (nome, salt, senha, cargo) VALUES (%s, %s, %s, %s)",
            (clean_name, salt, hashed, effective_role),
        )
        detail = (
            f"{clean_name} ({effective_role})" if actor != "terminal" else clean_name
        )
        audit(db, actor, "Usuário criado", detail)
    return effective_role


def reset_password(name: str, password: str) -> None:
    """Redefine a senha de um usuário existente e invalida suas sessões ativas."""
    clean_name = auth.validate_credentials(name, password)
    salt = secrets.token_bytes(16)
    hashed = auth.password_hash(password, salt)
    with database.get_connection() as db:
        cursor = db.execute(
            "UPDATE usuarios SET salt = %s, senha = %s, "
            "auth_version = auth_version + 1 WHERE nome = %s",
            (salt, hashed, clean_name),
        )
        if cursor.rowcount == 0:
            raise ValueError("Usuário não encontrado.")
        audit(db, "terminal", "Senha alterada", clean_name)
    auth.SESSIONS.revoke_user(clean_name)
