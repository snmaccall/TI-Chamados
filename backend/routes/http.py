"""Camada HTTP comum, recursos públicos e despacho para rotas da API."""

from __future__ import annotations

from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
import socket
import threading
from typing import Any
from urllib.parse import urlsplit

import psycopg

from backend import auth, database
from backend.config import (
    BODYLESS_POST_ROUTES,
    CSP_HEADER,
    FILES,
    MAX_BODY_SIZE,
    POST_ROUTES,
    REQUEST_TIMEOUT,
    ROOT,
    TICKET_ROUTES,
    trust_proxy,
)

from . import auth as auth_routes
from . import anexos, chamados, usuarios

logger = logging.getLogger("centro")


def _valid_origin(origin: str) -> bool:
    try:
        parsed = urlsplit(origin)
    except ValueError:
        return False
    return (
        parsed.scheme in ("http", "https")
        and bool(parsed.netloc)
        and parsed.path == ""
        and parsed.query == ""
        and parsed.fragment == ""
    )


def _valid_host(host: str) -> bool:
    if not host or any(ch in host for ch in (" ", "\t", "/", "\\", "@", "?", "#")):
        return False
    return not auth.has_control_chars(host)


class Handler(BaseHTTPRequestHandler):
    """Handler HTTP para páginas estáticas e API REST do Centro."""

    server_version = "Centro"
    sys_version = ""

    def setup(self) -> None:
        super().setup()
        if hasattr(self.request, "settimeout"):
            self.request.settimeout(REQUEST_TIMEOUT)

    def log_request(self, code="-", size="-") -> None:
        # A linha original da requisição pode incluir parâmetros privados.
        path = getattr(self, "path", "").partition("?")[0]
        logger.info("%s %s %r %s", self.address_string(), self.command, path, code)

    def log_message(self, format: str, *args: Any) -> None:
        logger.info("%s - evento HTTP", self.address_string())

    def client_ip(self) -> str:
        if trust_proxy():
            forwarded = self.headers.get("X-Forwarded-For", "")
            first = forwarded.split(",")[0].strip()
            if first and not auth.has_control_chars(first):
                return first
        return self.client_address[0] if self.client_address else "unknown"

    def cookie_token(self) -> str | None:
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", ""))
            morsel = cookie.get("centro_sessao")
            return morsel.value if morsel else None
        except ValueError:
            return None

    def session(self, refresh: bool = False) -> auth.Session | None:
        token = self.cookie_token()
        if not token:
            return None
        return auth.SESSIONS.get(token, refresh=refresh)

    def is_https(self) -> bool:
        if not trust_proxy():
            return False
        proto = self.headers.get("X-Forwarded-Proto", "")
        return proto.split(",")[0].strip().lower() == "https"

    def origin_allowed(self) -> bool:
        fetch_site = self.headers.get("Sec-Fetch-Site", "").strip().lower()
        if fetch_site == "cross-site":
            return False
        origin = (self.headers.get("Origin") or "").strip()
        if not origin or not _valid_origin(origin):
            return False
        host = self.headers.get("Host", "").strip()
        scheme = "https" if self.is_https() else "http"
        if _valid_host(host) and origin == f"{scheme}://{host}":
            return True
        external = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
        if external and origin == external:
            return True
        extra = os.environ.get("ALLOWED_ORIGINS", "")
        allowed = {item.strip().rstrip("/") for item in extra.split(",") if item.strip()}
        return origin in allowed

    def session_cookie(self, value: str, max_age: int | None = None) -> str:
        parts = [f"centro_sessao={value}", "HttpOnly", "SameSite=Strict", "Path=/"]
        if self.is_https():
            parts.append("Secure")
        if max_age is not None:
            parts.append(f"Max-Age={max_age}")
        return "; ".join(parts)

    def _send_security_headers(self) -> None:
        self.send_header("Content-Security-Policy", CSP_HEADER)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=(), payment=()",
        )
        if self.is_https():
            self.send_header(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )

    def json_response(
        self,
        status: int,
        data: dict[str, Any],
        cookie: str | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(
            data,
            ensure_ascii=False,
            default=lambda value: value.isoformat(),
        ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._send_security_headers()
        if cookie:
            self.send_header("Set-Cookie", cookie)
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def send_expired(self) -> None:
        token = self.cookie_token()
        if token:
            auth.SESSIONS.delete(token)
        self.json_response(
            401,
            {"erro": "Sessão expirada."},
            cookie=self.session_cookie("", max_age=0) if token else None,
        )

    def check_rate_limit(self, limiter: auth.RateLimiter, message: str) -> bool:
        allowed, retry_after = limiter.allow(self.client_ip())
        if not allowed:
            self.json_response(
                429,
                {"erro": message},
                extra_headers={"Retry-After": str(retry_after)},
            )
            return False
        return True

    def _serve_static(self, path: str, head_only: bool = False) -> None:
        filename, content_type = FILES[path]
        file_path = ROOT / "web" / filename
        try:
            stat = file_path.stat()
            etag = f'W/"{stat.st_mtime_ns:x}-{stat.st_size:x}"'
            if not head_only and self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "no-cache")
                self._send_security_headers()
                self.end_headers()
                return
            content = b"" if head_only else file_path.read_bytes()
        except OSError:
            logger.error("Arquivo estático ausente ou ilegível: %s", filename)
            self.send_error(404)
            return

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(stat.st_size))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("ETag", etag)
        self._send_security_headers()
        self.end_headers()
        if not head_only:
            self.wfile.write(content)

    def _ready(self) -> None:
        try:
            with database.get_connection() as db:
                db.execute("SELECT 1")
            ready = True
        except (psycopg.Error, database.DatabaseConfigError):
            ready = False
        if self.command == "HEAD":
            self.send_response(200 if ready else 503)
            self.send_header("Cache-Control", "no-store")
            self._send_security_headers()
            self.end_headers()
        else:
            self.json_response(200 if ready else 503, {"ok": ready})

    def do_HEAD(self) -> None:
        path = urlsplit(self.path).path
        if path == "/readyz":
            self._ready()
        elif path == "/healthz":
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self._send_security_headers()
            self.end_headers()
        elif path in FILES:
            self._serve_static(path, head_only=True)
        else:
            self.send_error(404)

    def do_GET(self) -> None:
        try:
            self.handle_get()
        except psycopg.Error as error:
            logger.error("Erro PostgreSQL em GET %r: %s", self.path.partition("?")[0], database.error_label(error))
            self.json_response(
                503, {"erro": "Não foi possível consultar o banco de dados."}
            )
        except Exception as error:
            logger.error("Erro inesperado em GET %r: %s", self.path.partition("?")[0], type(error).__name__)
            self.json_response(500, {"erro": "Erro interno do servidor."})

    def handle_get(self) -> None:
        path = urlsplit(self.path).path
        if path == "/readyz":
            self._ready()
            return
        if path == "/healthz":
            self.json_response(200, {"ok": True})
            return

        if path.startswith("/api/"):
            if not self.check_rate_limit(
                auth.API_LIMITER,
                "Muitas requisições em sequência. Aguarde alguns instantes.",
            ):
                return

        if path == "/api/chamados":
            chamados.listar(self)
            return
        if path.startswith("/api/anexos/"):
            anexos.baixar(self, path)
            return
        if path == "/api/sessao":
            auth_routes.sessao(self)
            return
        if path in ("/api/usuarios", "/api/logs", "/api/tecnicos"):
            usuarios.listar(self, path)
            return
        if path in FILES:
            self._serve_static(path)
            return
        self.send_error(404)

    def _read_body(self) -> bytes:
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) > 1 or "Transfer-Encoding" in self.headers:
            raise ValueError("Formato do corpo inválido.")
        length = int(lengths[0]) if lengths else 0
        if not 0 <= length <= MAX_BODY_SIZE:
            raise ValueError("Tamanho do corpo inválido.")
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise ValueError("Corpo incompleto.")
        return raw

    def _parse_json(self, path: str, raw: bytes) -> dict[str, Any]:
        if not raw and path in BODYLESS_POST_ROUTES:
            return {}
        content_type = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if content_type != "application/json":
            raise ValueError("Content-Type deve ser application/json.")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Corpo JSON deve ser um objeto.")
        return data

    def do_POST(self) -> None:
        try:
            self.handle_post()
        except psycopg.Error as error:
            logger.error("Erro PostgreSQL em POST %r: %s", self.path.partition("?")[0], database.error_label(error))
            self.json_response(
                503,
                {"erro": "Não foi possível concluir a operação no banco de dados."},
            )
        except Exception as error:
            logger.error("Erro inesperado em POST %r: %s", self.path.partition("?")[0], type(error).__name__)
            self.json_response(500, {"erro": "Erro interno do servidor."})

    def handle_post(self) -> None:
        path = urlsplit(self.path).path
        if (path in ("/api/chamados", "/api/mensagens")
                and self.headers.get_content_type() == "multipart/form-data"):
            anexos.receber(self, path)
            return
        # No Windows, fechar o socket com bytes pendentes pode descartar a resposta.
        # Limite a leitura antes de consumir e só interprete JSON após validar a origem.
        try:
            raw = self._read_body()
        except (ValueError, TimeoutError):
            self.json_response(400, {"erro": "Corpo de requisição inválido."})
            return
        if path not in POST_ROUTES:
            self.send_error(404)
            return
        if not self.origin_allowed():
            self.json_response(403, {"erro": "Origem não autorizada."})
            return
        if not self.check_rate_limit(
            auth.API_LIMITER,
            "Muitas requisições em sequência. Aguarde alguns instantes.",
        ):
            return

        try:
            data = self._parse_json(path, raw)
        except (ValueError, RecursionError):
            self.json_response(400, {"erro": "Dados inválidos."})
            return

        if path in TICKET_ROUTES:
            chamados.atualizar(self, path, data)
            return
        if path == "/api/logout":
            auth_routes.logout(self)
            return
        if path == "/api/atividade":
            auth_routes.atividade(self)
            return
        if path == "/api/usuarios":
            usuarios.criar(self, data)
            return
        if path == "/api/cargo":
            usuarios.alterar_cargo(self, data)
            return
        if path == "/api/login":
            auth_routes.login(self, data)
            return
        if path == "/api/cadastro":
            auth_routes.cadastro(self, data)
            return
        self.send_error(404)


class CentroHTTPServer(ThreadingHTTPServer):
    """Limita as conexões em atendimento antes de criar as threads."""

    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 32
    default_max_connections = 64
    _busy_response = (
        b"HTTP/1.1 503 Service Unavailable\r\n"
        b"Retry-After: 2\r\n"
        b"Content-Length: 0\r\n"
        b"Connection: close\r\n\r\n"
    )

    def __init__(self, server_address, RequestHandlerClass, bind_and_activate=True):
        try:
            limit = int(os.environ.get("HTTP_MAX_CONNECTIONS", self.default_max_connections))
        except ValueError:
            limit = self.default_max_connections
        self._slots = threading.BoundedSemaphore(max(1, limit))
        super().__init__(server_address, RequestHandlerClass, bind_and_activate)

    def process_request(self, request: socket.socket, client_address) -> None:
        if not self._slots.acquire(blocking=False):
            self._reject_busy(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            # Se a thread não iniciar, o servidor base fechará o socket.
            self._slots.release()
            raise

    def process_request_thread(self, request: socket.socket, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    def _reject_busy(self, request: socket.socket) -> None:
        try:
            request.setblocking(False)
            request.sendall(self._busy_response)
            # Reduz o risco de reset no Windows ao fechar com dados pendentes.
            # Leia só o que já chegou, sem parar a aceitação dos outros clientes.
            request.recv(MAX_BODY_SIZE + 8192)
        except OSError:
            pass
        finally:
            self.shutdown_request(request)
