"""Login, cadastro de colaborador e acompanhamento da sessão HTTP."""

from __future__ import annotations

import hmac
import secrets
from typing import TYPE_CHECKING, Any

from backend import auth, database
from backend.config import MAX_PASSWORD_LENGTH
from backend.services.usuarios import audit

if TYPE_CHECKING:
    from .http import Handler


def _start_session(
    request: Handler, session: auth.Session, profile: dict[str, str], status: int
) -> None:
    """Emite outro token apenas após a confirmação da transação de acesso."""
    token = auth.SESSIONS.create(session, replace_token=request.cookie_token())
    request.json_response(status, profile, request.session_cookie(token))


def cadastro(request: Handler, data: dict[str, Any]) -> None:
    """Cria exclusivamente colaboradores, sem recorrer à promoção inicial do terminal."""
    if not request.check_rate_limit(
        auth.REGISTER_LIMITER,
        "Muitas tentativas de cadastro. Aguarde alguns minutos e tente novamente.",
    ):
        return
    if data.keys() != {"usuario", "setor", "senha"}:
        request.json_response(400, {"erro": "Informe somente o usuário, o setor e a senha."})
        return
    try:
        name = auth.validate_username(data["usuario"])
        department = auth.validate_department(data["setor"])
        password = auth.validate_new_password(data["senha"])
    except ValueError as error:
        request.json_response(400, {"erro": str(error)})
        return
    if name.casefold() in {"admin", "terminal"}:
        request.json_response(400, {"erro": "Esse nome de usuário é reservado."})
        return

    salt = secrets.token_bytes(16)
    hashed = auth.password_hash(password, salt)
    role = "colaborador"
    with database.get_connection() as db:
        # Evita contas homônimas diferindo apenas por maiúsculas/minúsculas.
        if db.execute(
            "SELECT 1 FROM usuarios WHERE lower(nome) = lower(%s)", (name,)
        ).fetchone():
            row = None
        else:
            # A chave única decide cadastros simultâneos. A versão pertence à senha inserida.
            row = db.execute(
                "INSERT INTO usuarios (nome, salt, senha, cargo, setor) VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT (nome) DO NOTHING RETURNING auth_version",
                (name, salt, hashed, role, department),
            ).fetchone()
            if row:
                audit(db, name, "Cadastro de colaborador")
    if not row:
        request.json_response(409, {"erro": "Já existe um usuário com esse nome."})
        return
    _start_session(request, auth.Session(name, row[0]), auth.user_profile(name, role, department), 201)


def sessao(request: Handler) -> None:
    session = request.session()
    if not session:
        request.send_expired()
        return
    with database.get_connection() as db:
        profile = session.profile(db)
    if not profile:
        request.send_expired()
        return
    request.json_response(200, profile)


def login(request: Handler, data: dict[str, Any]) -> None:
    if not request.check_rate_limit(
        auth.LOGIN_LIMITER,
        "Muitas tentativas de acesso. Aguarde alguns instantes e tente novamente.",
    ):
        return
    raw_name = data.get("usuario")
    password = data.get("senha")
    if not isinstance(raw_name, str) or not isinstance(password, str):
        request.json_response(400, {"erro": "Dados inválidos."})
        return
    try:
        clean_name = auth.validate_username(raw_name)
    except ValueError:
        request.json_response(400, {"erro": "Informe um nome de usuário válido."})
        return
    if not password or len(password) > MAX_PASSWORD_LENGTH:
        request.json_response(401, {"erro": "Usuário ou senha inválidos."})
        return

    with database.get_connection() as db:
        user = db.execute(
            "SELECT salt, senha, auth_version FROM usuarios WHERE nome = %s",
            (clean_name,),
        ).fetchone()

    salt = bytes(user[0]) if user else bytes(16)
    calculated = auth.password_hash(password, salt)
    if not user or not hmac.compare_digest(calculated, bytes(user[1])):
        with database.get_connection() as db:
            audit(db, clean_name, "Tentativa de acesso recusada")
        request.json_response(401, {"erro": "Usuário ou senha inválidos."})
        return

    # Uma redefinição de senha ou cargo pode ter ocorrido durante o cálculo do hash.
    session = auth.Session(clean_name, user[2])
    with database.get_connection() as db:
        profile = session.profile(db, for_share=True)
        audit(db, clean_name, "Acesso realizado" if profile else "Tentativa de acesso recusada")
    if not profile:
        request.json_response(401, {"erro": "Usuário ou senha inválidos."})
        return
    _start_session(request, session, profile, 200)


def logout(request: Handler) -> None:
    token = request.cookie_token()
    if token:
        auth.SESSIONS.delete(token)
    request.json_response(200, {"ok": True}, request.session_cookie("", max_age=0))


def atividade(request: Handler) -> None:
    session = request.session()
    if not session:
        request.send_expired()
        return
    with database.get_connection() as db:
        role = session.role(db)
    if not role or request.session(refresh=True) != session:
        request.send_expired()
        return
    request.json_response(200, {"ok": True})
