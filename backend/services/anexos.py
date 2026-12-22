"""Imagens privadas de chamados. Só a rota de leitura de arquivo consulta o conteúdo."""

from dataclasses import dataclass
from io import BytesIO
from typing import Any
from uuid import uuid4

from PIL import Image, ImageOps

from .filtros import TicketError

MAX_FILES = 3
MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 25_000_000
MAX_DIMENSION = 2560
FORMATS = {
    "PNG": ("image/png", (".png",)),
    "JPEG": ("image/jpeg", (".jpg", ".jpeg")),
    "WEBP": ("image/webp", (".webp",)),
}


@dataclass(frozen=True, slots=True)
class Imagem:
    name: str
    mime: str
    content: bytes
    thumbnail: bytes


def _has_alpha(image: Image.Image) -> bool:
    return "A" in image.getbands() or "transparency" in image.info


def _encode_clean(image: Image.Image, fmt: str) -> bytes:
    """Re-codifica os pixels puros no formato original, removendo EXIF e bytes extras."""
    mode = "RGB" if fmt == "JPEG" or not _has_alpha(image) else "RGBA"
    converted = image.convert(mode)
    clean = Image.frombytes(converted.mode, converted.size, converted.tobytes())

    def encode(quality: int | None = None) -> bytes:
        output = BytesIO()
        if fmt == "JPEG":
            clean.save(output, "JPEG", quality=quality or 90, optimize=True)
        elif fmt == "WEBP":
            clean.save(output, "WEBP", quality=quality or 90)
        else:
            clean.save(output, "PNG", optimize=True)
        return output.getvalue()

    data = encode()
    if len(data) > MAX_BYTES and fmt in ("JPEG", "WEBP"):
        data = encode(quality=82)
    return data


def validar(name: str, content: bytes, declared: str = "") -> Imagem:
    if not content:
        raise TicketError(400, "A imagem está vazia.")
    if len(content) > MAX_BYTES:
        raise TicketError(413, "Cada imagem pode ter até 5 MB.")
    name = name.strip()
    if (not name or len(name) > 160 or not name.isprintable()
            or any(c in name for c in '/\\:*?"<>|')):
        raise TicketError(400, "Use um nome de arquivo válido com até 160 caracteres.")

    try:
        with Image.open(BytesIO(content), formats=tuple(FORMATS)) as image:
            fmt = image.format
            mime, extensions = FORMATS[fmt]
            if not name.lower().endswith(extensions) or declared not in ("", mime, "application/octet-stream"):
                raise TicketError(400, "A extensão ou o tipo não corresponde à imagem.")
            if image.width * image.height > MAX_PIXELS:
                raise TicketError(413, "Use imagens de até 25 megapixels.")
            if getattr(image, "is_animated", False):
                raise TicketError(400, "Envie uma imagem estática.")
            image.verify()

        # Re-codifica original e miniatura a partir dos pixels puros, removendo EXIF/GPS e bytes extras.
        with Image.open(BytesIO(content), formats=tuple(FORMATS)) as image:
            image.load()
            ImageOps.exif_transpose(image, in_place=True)
            image.thumbnail((MAX_DIMENSION, MAX_DIMENSION))
            sanitized = _encode_clean(image, fmt)
            image.thumbnail((320, 240))
            thumb_img = image.convert("RGBA")
            thumb_clean = Image.frombytes(thumb_img.mode, thumb_img.size, thumb_img.tobytes())
            thumb = BytesIO()
            thumb_clean.save(thumb, "WEBP", quality=85)
    except (Image.DecompressionBombError, OSError, ValueError, SyntaxError, EOFError, OverflowError) as error:
        raise TicketError(400, "Imagem inválida. Use PNG, JPG ou WebP.") from error
    if len(sanitized) > MAX_BYTES:
        raise TicketError(413, "Cada imagem pode ter até 5 MB.")
    return Imagem(name, mime, sanitized, thumb.getvalue())


def salvar(db: Any, number: int, message: int | None, images: tuple[Imagem, ...]) -> None:
    for position, image in enumerate(images, 1):
        db.execute(
            """INSERT INTO anexos(id, chamado, mensagem, ordem, nome, mime, tamanho, conteudo, miniatura)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (uuid4(), number, message, position, image.name, image.mime,
             len(image.content), image.content, image.thumbnail),
        )


def listar(cur: Any, number: int, opening: dict | None, rows: list, *, events_only=False) -> None:
    """Só consulta metadados da página visível. Os binários têm uma rota própria."""
    messages = {m["id"]: m for m in rows}
    ids = {f"m{i}": int(key) for i, key in enumerate(messages)}
    where = ["mensagem IS NULL"] if opening is not None else []
    if ids:
        placeholders = ", ".join(f"%({name})s" for name in ids)
        where.append(f"mensagem IN ({placeholders})")
    if not where:
        return
    fields = "" if events_only else ', CAST(id AS text) AS id, nome AS name, tamanho AS size'
    cur.execute(
        f"""SELECT CAST(mensagem AS text) AS message{fields}
            FROM anexos WHERE chamado = %(number)s AND ({" OR ".join(where)})
            ORDER BY mensagem, ordem""",
        {"number": number, **ids},
    )
    for row in cur:
        message = row.pop("message")
        target = opening if message is None else messages.get(message)
        if target is None:
            continue
        if events_only:
            target["attachmentCount"] = target.get("attachmentCount", 0) + 1
        else:
            target.setdefault("attachments", []).append(row)
