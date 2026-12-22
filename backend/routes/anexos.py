"""Upload multipart e leitura autenticada de imagens de um chamado."""

from __future__ import annotations

from contextlib import ExitStack
import json
import re
import threading
from typing import TYPE_CHECKING
from urllib.parse import quote, urlsplit

from werkzeug.exceptions import BadRequest, RequestEntityTooLarge
from werkzeug.formparser import default_stream_factory, parse_form_data

from backend import auth, database
from backend.config import MAX_BODY_SIZE
from backend.services.anexos import MAX_BYTES, MAX_FILES, validar
from backend.services.filtros import TicketError
from . import chamados

if TYPE_CHECKING:
    from .http import Handler

MAX_UPLOAD = MAX_FILES * MAX_BYTES + MAX_BODY_SIZE + 16384
# Restringe a memória usada pela decodificação, independente do limite de threads HTTP.
_slots = threading.BoundedSemaphore(2)
_PATH = re.compile(r"/api/anexos/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})(/miniatura)?")


def _parse(request: Handler):
    lengths = request.headers.get_all("Content-Length", [])
    if len(lengths) != 1 or "Transfer-Encoding" in request.headers or not lengths[0].isascii() or not lengths[0].isdigit():
        raise TicketError(400, "Tamanho do envio inválido.")
    length = int(lengths[0])
    if length > MAX_UPLOAD:
        raise RequestEntityTooLarge()
    # O parser pode interromper a leitura antes de devolver os arquivos, inclusive no 4º anexo.
    with ExitStack() as streams:
        def open_upload(**kwargs):
            return streams.enter_context(default_stream_factory(**kwargs))

        _, form, files = parse_form_data(
            {"wsgi.input": request.rfile, "CONTENT_LENGTH": str(length),
             "CONTENT_TYPE": request.headers["Content-Type"], "REQUEST_METHOD": "POST"},
            stream_factory=open_upload, max_content_length=MAX_UPLOAD,
            max_form_memory_size=2 * MAX_BODY_SIZE, max_form_parts=MAX_FILES + 1, silent=False,
        )
        payloads = form.getlist("data")
        uploads = files.getlist("images")
        if (set(form) != {"data"} or len(payloads) != 1 or len(payloads[0].encode()) > MAX_BODY_SIZE
                or set(files) != {"images"} or not 1 <= len(uploads) <= MAX_FILES):
            raise TicketError(400, "Informe os dados e de 1 a 3 imagens.")
        data = json.loads(payloads[0])
        if not isinstance(data, dict):
            raise TicketError(400, "Dados inválidos.")
        images = tuple(
            validar(f.filename or "", f.stream.read(MAX_BYTES + 1), f.mimetype) for f in uploads
        )
        return data, images


def _drain_buffered(request: Handler, limit: int = 262_144) -> None:
    """Drena sem bloquear bytes já no buffer TCP para evitar RST no Windows."""
    sock = getattr(request, "connection", None)
    if sock is None or not hasattr(sock, "setblocking"):
        return
    try:
        sock.setblocking(False)
        remaining = limit
        while remaining > 0:
            chunk = sock.recv(min(remaining, 65536))
            if not chunk:
                break
            remaining -= len(chunk)
    except OSError:
        pass


def _reject(
    request: Handler,
    status: int,
    data: dict,
    extra_headers: dict[str, str] | None = None,
) -> None:
    """Responde erro de upload encerrando a conexão sem dessincronizar keep-alive."""
    request.close_connection = True
    headers = {"Connection": "close", **(extra_headers or {})}
    request.json_response(status, data, extra_headers=headers)
    try:
        request.wfile.flush()
    except OSError:
        pass
    _drain_buffered(request)


def receber(request: Handler, path: str) -> None:
    if not request.origin_allowed():
        _reject(request, 403, {"erro": "Origem não autorizada."})
        return
    if not request.check_rate_limit(auth.API_LIMITER, "Aguarde alguns instantes antes de enviar."):
        request.close_connection = True
        _drain_buffered(request)
        return
    if not request.session():
        request.close_connection = True
        request.send_expired()
        _drain_buffered(request)
        return
    if not _slots.acquire(blocking=False):
        _reject(
            request,
            503,
            {"erro": "Há outros envios em andamento. Tente novamente em instantes."},
            extra_headers={"Retry-After": "3"},
        )
        return
    try:
        try:
            data, images = _parse(request)
        except RequestEntityTooLarge:
            _reject(request, 413, {"erro": "Envie até 3 imagens de no máximo 5 MB cada."})
            return
        except TicketError as error:
            _reject(request, error.status, {"erro": str(error)})
            return
        except (BadRequest, ValueError, RecursionError, TimeoutError):
            _reject(request, 400, {"erro": "Envio de imagens inválido ou incompleto."})
            return
        # Só ocupa uma conexão depois de receber e validar todos os arquivos.
        chamados.atualizar(request, path, data, images)
    finally:
        _slots.release()


def baixar(request: Handler, path: str) -> None:
    session = request.session()
    if not session:
        request.send_expired()
        return
    match = _PATH.fullmatch(path)
    if not match:
        request.json_response(404, {"erro": "Imagem não encontrada."})
        return
    identifier, thumb = match.groups()
    field = "miniatura" if thumb else "conteudo"
    with database.get_connection() as db:
        role = session.role(db, for_share=True)
        if role:
            row = db.execute(
                f"""SELECT a.nome, a.mime, a.{field}
                    FROM anexos a JOIN chamados c ON c.id = a.chamado
                    WHERE a.id = %s AND (c.owner = %s OR %s)""",
                (identifier, session.name, role == "admin"),
            ).fetchone()
    if not role:
        request.send_expired()
        return
    if not row:
        request.json_response(404, {"erro": "Imagem não encontrada."})
        return
    name, mime, raw = row
    mode = "attachment" if urlsplit(request.path).query == "download=1" else "inline"
    if thumb:
        mime, name = "image/webp", "miniatura.webp"
    request.send_response(200)
    request.send_header("Content-Type", mime)
    request.send_header("Content-Disposition", f"{mode}; filename*=UTF-8''{quote(name, safe='')}")
    request.send_header("Content-Length", str(len(raw)))
    request.send_header("Cache-Control", "private, no-store")
    request.send_header("Cross-Origin-Resource-Policy", "same-origin")
    request.send_header("Content-Security-Policy", "default-src 'none'; sandbox; frame-ancestors 'none'")
    request.send_header("X-Content-Type-Options", "nosniff")
    request.send_header("Referrer-Policy", "no-referrer")
    request.end_headers()
    request.wfile.write(raw)
