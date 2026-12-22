"""Consulta de logs e gerenciamento de usuários pelo administrador."""

from __future__ import annotations

import secrets
from typing import TYPE_CHECKING, Any

import psycopg

from backend import auth, database
from backend.services import chamados
from backend.services.usuarios import audit

if TYPE_CHECKING:
    from .http import Handler


def _require_admin(request: Handler, db: Any, session: auth.Session) -> bool:
    role = session.role(db, for_share=True)
    if not role:
        request.send_expired()
        return False
    if role != "admin":
        request.json_response(403, {"erro": "Acesso restrito a administradores."})
        return False
    return True


def listar(request: Handler, path: str) -> None:
    session = request.session()
    if not session:
        request.send_expired()
        return
    with database.get_connection() as db:
        if not _require_admin(request, db, session):
            return
        if path == "/api/tecnicos":
            rows = db.execute(
                """SELECT u.nome, count(c.id) FROM usuarios u
                   LEFT JOIN chamados c ON c.assignee = u.nome AND c.status IN ('Aberto', 'Em andamento')
                   WHERE u.cargo = 'admin' GROUP BY u.nome ORDER BY lower(u.nome), u.nome"""
            ).fetchall()
        elif path == "/api/logs":
            rows = db.execute(
                "SELECT data, usuario, acao, detalhe "
                "FROM logs ORDER BY id DESC LIMIT 200"
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT nome, cargo, setor FROM usuarios ORDER BY nome"
            ).fetchall()

    if path == "/api/tecnicos":
        request.json_response(200, {"tecnicos": [{"nome": name, "ativos": count} for name, count in rows]})
    elif path == "/api/logs":
        request.json_response(
            200,
            {
                "logs": [
                    {
                        "data": date,
                        "usuario": actor,
                        "acao": action,
                        "detalhe": detail,
                    }
                    for date, actor, action, detail in rows
                ]
            },
        )
    else:
        request.json_response(
            200,
            {
                "usuarios": [auth.user_profile(*row) for row in rows]
            },
        )


def criar(request: Handler, data: dict[str, Any]) -> None:
    session = request.session()
    if not session:
        request.send_expired()
        return
    with database.get_connection() as db:
        if not _require_admin(request, db, session):
            return

    role = data.get("cargo", "colaborador")
    if role not in ("admin", "colaborador"):
        request.json_response(400, {"erro": "Cargo inválido."})
        return
    try:
        clean_name = auth.validate_username(data.get("usuario"))
        department = auth.validate_department(data.get("setor"))
        password = auth.validate_new_password(data.get("senha"))
    except ValueError as error:
        request.json_response(400, {"erro": str(error)})
        return

    salt = secrets.token_bytes(16)
    hashed = auth.password_hash(password, salt)
    try:
        with database.get_connection() as db:
            if request.session() != session:
                request.send_expired()
                return
            if not _require_admin(request, db, session):
                return
            if db.execute(
                "SELECT 1 FROM usuarios WHERE lower(nome) = lower(%s)", (clean_name,)
            ).fetchone():
                request.json_response(
                    409, {"erro": "Já existe um usuário com esse nome."}
                )
                return
            db.execute(
                "INSERT INTO usuarios (nome, salt, senha, cargo, setor) "
                "VALUES (%s, %s, %s, %s, %s)",
                (clean_name, salt, hashed, role, department),
            )
            audit(db, session.name, "Usuário criado", f"{clean_name} ({role})")
    except psycopg.errors.UniqueViolation:
        request.json_response(
            409, {"erro": "Já existe um usuário com esse nome."}
        )
        return
    request.json_response(
        201, {"ok": True, "usuario": auth.user_profile(clean_name, role, department)}
    )


def alterar_cargo(request: Handler, data: dict[str, Any]) -> None:
    session = request.session()
    if not session:
        request.send_expired()
        return
    role = data.get("cargo")
    if role not in ("admin", "colaborador"):
        request.json_response(400, {"erro": "Dados inválidos."})
        return
    try:
        target = auth.validate_username(data.get("usuario"))
    except ValueError:
        request.json_response(400, {"erro": "Dados inválidos."})
        return

    with database.get_connection() as db:
        if not _require_admin(request, db, session):
            return
        if target == session.name and role != "admin":
            request.json_response(
                400,
                {"erro": "Você não pode remover seu próprio acesso de administrador."},
            )
            return
        target_row = db.execute(
            "SELECT cargo FROM usuarios WHERE nome = %s FOR UPDATE", (target,)
        ).fetchone()
        if not target_row:
            request.json_response(404, {"erro": "Usuário não encontrado."})
            return
        if target_row[0] != role:
            if role == "colaborador":
                chamados.liberar_atendimentos(db, session.name, target)
            db.execute(
                "UPDATE usuarios SET cargo = %s, auth_version = auth_version + 1 "
                "WHERE nome = %s",
                (role, target),
            )
            audit(db, session.name, "Cargo alterado", f"{target}: {role}")
    request.json_response(200, {"ok": True})
