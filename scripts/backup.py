"""Cópia, verificação e ensaio de restauração das tabelas do Centro."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
from typing import Iterator

import psycopg
from psycopg.conninfo import conninfo_to_dict


LEGACY_TABLES = ("usuarios", "logs", "chamados", "mensagens", "avisos", "importacoes")
HISTORY_TABLES = (*LEGACY_TABLES, "eventos_chamado")
TABLES = (*HISTORY_TABLES, "anexos")
IDENTITIES = ("logs", "chamados", "mensagens")
SEQUENCES = tuple(f"{table}_id_seq" for table in IDENTITIES)


class BackupError(RuntimeError):
    """Erro operacional sem credenciais ou conteúdo do banco."""


def _connection(variable: str) -> dict[str, str]:
    raw = os.environ.get(variable, "").strip()
    params = conninfo_to_dict(raw)
    allowed = {"host", "port", "user", "dbname", "password", "sslmode", "sslrootcert"}
    if not all(params.get(k) for k in ("host", "user", "dbname")):
        raise BackupError(f"Informe host, usuário e banco em {variable}.")
    if params.keys() - allowed or "," in params["host"] or "," in params.get("port", ""):
        raise BackupError(f"Use uma conexão direta ou de sessão com um único host em {variable}.")
    if any("\n" in value or "\r" in value for value in params.values()):
        raise BackupError(f"Parâmetros inválidos em {variable}.")
    params.setdefault("port", "5432")
    if params.get("sslmode") not in ("verify-full", "verify-ca"):
        params["sslmode"] = "require"
    return params


@contextmanager
def _environment(params: dict[str, str]) -> Iterator[dict[str, str]]:
    # Nenhuma URL ou senha é repassada na linha de comando dos clientes.
    env = {
        k: v for k, v in os.environ.items()
        if not k.upper().startswith("PG") and k.upper() not in ("DATABASE_URL", "TEST_DATABASE_URL")
    }
    env.update(LC_ALL="C", PGCONNECT_TIMEOUT="10")
    for key, value in params.items():
        if key != "password":
            env["PGDATABASE" if key == "dbname" else "PG" + key.upper()] = value
    if not params.get("password"):
        yield env
        return
    with tempfile.TemporaryDirectory() as temp:
        file = Path(temp) / "pgpass"
        fields = ("host", "port", "dbname", "user", "password")
        escaped = [params[key].replace("\\", "\\\\").replace(":", "\\:") for key in fields]
        with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
            out.write((":".join(escaped) + "\n").encode("utf-8"))
        env["PGPASSFILE"] = str(file)
        yield env


def _run(args: list[str], params: dict[str, str] | None = None, *, listing: bool = False) -> bytes:
    with _environment(params or {}) as env:
        try:
            result = subprocess.run(
                args, env=env, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                stdout=subprocess.PIPE if listing else subprocess.DEVNULL,
                timeout=3600, check=True,
            )
        except FileNotFoundError:
            raise BackupError(f"{args[0]} não encontrado. Confira o PATH.") from None
        except subprocess.SubprocessError:
            raise BackupError(
                f"Falha no {args[0]}. Confira a versão do cliente, conexão, permissões e espaço."
            ) from None
        return result.stdout or b""


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        if stream.read(5) != b"PGDMP":
            raise BackupError("Arquivo incompleto ou em formato inesperado.")
        stream.seek(0)
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _check_contents(path: Path, tables: tuple[str, ...] | None = None) -> tuple[str, ...]:
    toc = _run(["pg_restore", "--list", str(path)], listing=True).decode("utf-8", "replace")
    if tables is None:
        # Aceita arquivos anteriores à atualização, sem dispensar a nova tabela em cópias atuais.
        tables = HISTORY_TABLES if "TABLE DATA public eventos_chamado " in toc else LEGACY_TABLES
        if "TABLE DATA public anexos " in toc:
            tables = TABLES
    for kind, expected in (("TABLE DATA", tables), ("SEQUENCE SET", SEQUENCES)):
        found = re.findall(rf"^\d+;\s+\d+\s+\d+\s+{kind} public (\S+)", toc, re.MULTILINE)
        if sorted(found) != sorted(expected):
            raise BackupError("Faltam tabelas ou sequências do Centro no arquivo.")
    # Percorre também os blocos comprimidos. A listagem sozinha só testa o índice.
    _run(["pg_restore", "--file=-", str(path)])
    return tables


def create(directory: Path) -> Path:
    source = _connection("DATABASE_URL")
    directory = directory.resolve()
    if directory.is_relative_to(Path(__file__).resolve().parents[1]):
        raise BackupError("Escolha uma pasta privada fora do projeto.")
    if os.environ.get("PGHOSTADDR") or os.environ.get("PGSERVICE"):
        raise BackupError("Use DATABASE_URL sem parâmetros de roteamento do ambiente.")
    with psycopg.connect(**source, connect_timeout=10) as db:
        has_history, has_images = db.execute(
            """SELECT to_regclass('public.eventos_chamado') IS NOT NULL,
                      to_regclass('public.anexos') IS NOT NULL"""
        ).fetchone()
    tables = HISTORY_TABLES if has_history else LEGACY_TABLES
    if has_images:
        tables = TABLES
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    folder = directory / f"centro-{stamp}-{secrets.token_hex(4)}"
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    path = folder / "centro.dump"
    _run([
        "pg_dump", "--no-password", "--format=custom", "--no-privileges", "--strict-names",
        "--lock-wait-timeout=15s", "--file", str(path),
        *(f"--table=public.{name}" for name in (*tables, *SEQUENCES)),
    ], source)
    checksum = _digest(path)
    _check_contents(path, tables)
    with path.with_suffix(".dump.sha256").open("x", encoding="ascii") as file:
        file.write(f"{checksum}  centro.dump\n")
    return path


def verify(path: Path) -> tuple[str, ...]:
    path = path.resolve(strict=True)
    digest = path.with_suffix(".dump.sha256").read_text(encoding="ascii").strip()
    if digest != f"{_digest(path)}  centro.dump":
        raise BackupError("O SHA-256 do arquivo não confere.")
    return _check_contents(path)


def _check_target(db: psycopg.Connection, name: str) -> None:
    current, occupied = db.execute(
        """SELECT current_database(), EXISTS (
            SELECT 1 FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
        )"""
    ).fetchone()
    if current != name or occupied:
        raise BackupError("O destino precisa ser o banco de teste confirmado e estar vazio.")


def _check_restore(db: psycopg.Connection, tables: tuple[str, ...] = TABLES) -> None:
    # Os nomes abaixo são constantes do projeto, nunca valores fornecidos pelo usuário.
    protected = db.execute(
        """SELECT relname FROM pg_catalog.pg_class
           WHERE relnamespace = 'public'::regnamespace AND relkind = 'r' AND relrowsecurity"""
    ).fetchall()
    if {name for (name,) in protected} != set(tables):
        raise BackupError("Tabelas ausentes ou proteção por linha inativa após a restauração.")
    for table in IDENTITIES:
        valid, = db.execute(
            f"""SELECT last_value + is_called::int > COALESCE((SELECT max(id)
                FROM public.{table}), 0) FROM public.{table}_id_seq"""
        ).fetchone()
        if not valid:
            raise BackupError(f"Sequência incompatível com os IDs restaurados de {table}.")


def rehearse(path: Path, confirmed: str) -> None:
    source = _connection("DATABASE_URL")
    target = _connection("TEST_DATABASE_URL")
    if os.environ.get("PGHOSTADDR") or os.environ.get("PGSERVICE"):
        raise BackupError("Use TEST_DATABASE_URL sem parâmetros de roteamento do ambiente.")
    if (
        not re.fullmatch(r"centro_teste(?:_[a-z0-9_]+)?", confirmed)
        or target["dbname"] != confirmed
        or source["dbname"].casefold() == confirmed
    ):
        raise BackupError("Confirme um banco de teste separado, como centro_teste ou centro_teste_01.")
    path = path.resolve(strict=True)
    tables = verify(path)
    with psycopg.connect(**target, connect_timeout=10, autocommit=True) as db:
        _check_target(db, confirmed)
        _run([
            "pg_restore", "--no-password", "--single-transaction", "--no-owner",
            "--no-privileges", "--no-tablespaces", "--dbname", confirmed, str(path),
        ], target)
        _check_restore(db, tables)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("criar").add_argument("--diretorio", type=Path, required=True)
    actions.add_parser("verificar").add_argument("arquivo", type=Path)
    restore = actions.add_parser("testar-restauracao")
    restore.add_argument("arquivo", type=Path)
    restore.add_argument("--confirmar-banco", required=True)
    args = parser.parse_args()
    try:
        if args.action == "criar":
            print("Backup verificado em", create(args.diretorio))
        elif args.action == "verificar":
            verify(args.arquivo)
            print("SHA-256 e leitura do arquivo conferidos.")
        else:
            rehearse(args.arquivo, args.confirmar_banco)
            print("Restauração de teste concluída. O banco de teste contém dados sensíveis.")
    except BackupError as exc:
        print(exc, file=sys.stderr)
        return 1
    except (psycopg.Error, OSError, ValueError):
        print("Falha na operação. Verifique os arquivos, permissões e conexão.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
