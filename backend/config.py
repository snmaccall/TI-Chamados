"""Configuração do portal e lista explícita de recursos públicos."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TICKET_ROUTES = (
    "/api/chamados",
    "/api/chamados/cancelar",
    "/api/mensagens",
    "/api/status",
    "/api/atribuicao",
    "/api/avisos/lidos",
)
BODYLESS_POST_ROUTES = frozenset({"/api/logout", "/api/atividade"})
POST_ROUTES = frozenset(
    (
        "/api/login",
        "/api/cadastro",
        "/api/cargo",
        "/api/usuarios",
        "/api/atividade",
        "/api/logout",
        *TICKET_ROUTES,
    )
)

PORT = int(os.environ.get("PORT", "8765"))
HOST = os.environ.get("HOST", "0.0.0.0" if os.environ.get("RENDER_EXTERNAL_URL") else "127.0.0.1")

SESSION_TIMEOUT = 30 * 60
MAX_SESSIONS = 5000
MAX_BODY_SIZE = 65536
REQUEST_TIMEOUT = 30.0

MAX_USERNAME_LENGTH = 100
MAX_DEPARTMENT_LENGTH = 100
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 256
PBKDF2_ITERATIONS = 600_000

CSP_HEADER = (
    "default-src 'self'; "
    "base-uri 'self'; "
    "object-src 'none'; "
    "frame-ancestors 'none'; "
    "form-action 'self'; "
    "script-src 'self'; "
    "style-src 'self' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data: blob:; "
    "connect-src 'self'; "
    "manifest-src 'self'; "
    "worker-src 'self'"
)

# Mantenha a lista explícita para que só os arquivos públicos sejam servidos.
_JS = "text/javascript; charset=utf-8"
FILES: dict[str, tuple[str, str]] = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/css/style.css": ("css/style.css", "text/css; charset=utf-8"),
    "/js/app.js": ("js/app.js", _JS),
    "/js/local.js": ("js/local.js", _JS),
    "/js/auth.js": ("js/auth.js", _JS),
    "/js/chamados.js": ("js/chamados.js", _JS),
    "/js/paginacao.js": ("js/paginacao.js", _JS),
    "/js/atribuicao.js": ("js/atribuicao.js", _JS),
    "/js/anexos.js": ("js/anexos.js", _JS),
    "/js/historico.js": ("js/historico.js", _JS),
    "/js/notificacoes.js": ("js/notificacoes.js", _JS),
    "/js/admin.js": ("js/admin.js", _JS),
    "/js/ui.js": ("js/ui.js", _JS),
    "/manifest.json": ("manifest.json", "application/manifest+json; charset=utf-8"),
    "/sw.js": ("sw.js", _JS),
    "/assets/icon.svg": ("assets/icon.svg", "image/svg+xml"),
    "/assets/icon-192.png": ("assets/icon-192.png", "image/png"),
    "/assets/icon-512.png": ("assets/icon-512.png", "image/png"),
}

# A versão anterior do HTML carregava um script clássico e ícones na raiz.
FILES.update({
    "/app.js": ("js/legacy.js", _JS),
    "/style.css": FILES["/css/style.css"],
    "/icon.svg": FILES["/assets/icon.svg"],
    "/icon-192.png": FILES["/assets/icon-192.png"],
    "/icon-512.png": FILES["/assets/icon-512.png"],
    "/favicon.ico": FILES["/assets/icon-192.png"],
})


def trust_proxy() -> bool:
    """Define se cabeçalhos de proxy reverso (X-Forwarded-*) são confiáveis."""
    raw = os.environ.get("TRUST_PROXY", "").strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return bool(os.environ.get("RENDER_EXTERNAL_URL"))
