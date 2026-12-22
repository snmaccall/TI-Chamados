"""Conexão, pool thread-safe e inicialização do schema PostgreSQL."""

from __future__ import annotations

import atexit
from contextlib import contextmanager
import math
import os
from pathlib import Path
import threading
import time
from typing import Callable, Iterator

import psycopg
from psycopg.pq import TransactionStatus

DEFAULT_POOL_MAX_SIZE = 8
DEFAULT_POOL_TIMEOUT = 5.0
DEFAULT_POOL_MAX_IDLE = 120.0
DEFAULT_POOL_PING_AGE = 30.0


class DatabaseConfigError(RuntimeError):
    """Configuração de conexão com o banco ausente ou inválida."""


def error_label(error: BaseException) -> str:
    """Evita registrar credenciais ou conteúdo de linhas em erros PostgreSQL."""
    if not isinstance(error, psycopg.Error):
        return str(error)
    code = error.sqlstate
    return f"{type(error).__name__}[{code}]" if code else type(error).__name__


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        return default


def _env_float(name: str, default: float, minimum: float = 0.0) -> float:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        value = float(raw)
        return max(minimum, value) if math.isfinite(value) else default
    except ValueError:
        return default


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise DatabaseConfigError(
            "Configure DATABASE_URL com a conexão PostgreSQL do Supabase."
        )
    return url


def connect() -> psycopg.Connection:
    """Abre uma nova conexão PostgreSQL com TLS obrigatório."""
    return psycopg.connect(
        _database_url(),
        sslmode="require",
        connect_timeout=10,
        prepare_threshold=None,
        keepalives=1,
        keepalives_idle=30,
        keepalives_interval=10,
        keepalives_count=3,
    )


def _safe_close(conn: psycopg.Connection) -> None:
    try:
        if not conn.closed:
            conn.close()
    except Exception:
        pass


def _is_idle(conn: psycopg.Connection) -> bool:
    if conn.closed or getattr(conn, "broken", False):
        return False
    info = getattr(conn, "info", None)
    if info is None:
        return True
    return info.transaction_status == TransactionStatus.IDLE


class ConnectionPool:
    """Pool LIFO com limite total de conexões e espera por vaga em segundos."""

    def __init__(
        self,
        factory: Callable[[], psycopg.Connection] = connect,
        max_size: int = DEFAULT_POOL_MAX_SIZE,
        max_idle: float = DEFAULT_POOL_MAX_IDLE,
        ping_age: float = DEFAULT_POOL_PING_AGE,
        clock: Callable[[], float] = time.monotonic,
        timeout: float = DEFAULT_POOL_TIMEOUT,
    ) -> None:
        self._factory = factory
        self._max_size = max(1, max_size)
        self._timeout = min(threading.TIMEOUT_MAX, max(0.0, timeout))
        self._max_idle = max(0.0, max_idle)
        self._ping_age = max(0.0, ping_age)
        self._clock = clock
        self._condition = threading.Condition()
        self._idle: list[tuple[psycopg.Connection, float]] = []
        self._size = 0  # Inclui conexões ociosas, em uso e em abertura.
        self._closed = False

    def _reusable(self, conn: psycopg.Connection, last_used: float) -> bool:
        age = self._clock() - last_used
        if age > self._max_idle or not _is_idle(conn):
            return False
        if age >= self._ping_age:
            try:
                conn.execute("SELECT 1").fetchone()
                conn.rollback()
            except Exception:
                return False
        return True

    def _discard(self, conn: psycopg.Connection | None) -> None:
        try:
            if conn is not None:
                _safe_close(conn)
        finally:
            with self._condition:
                self._size -= 1
                self._condition.notify()

    def _acquire(self) -> psycopg.Connection:
        deadline = time.monotonic() + self._timeout
        while True:
            with self._condition:
                if not self._condition.wait_for(
                    lambda: self._closed or bool(self._idle) or self._size < self._max_size,
                    timeout=max(0.0, deadline - time.monotonic()),
                ):
                    raise psycopg.OperationalError("Tempo de espera por conexão esgotado.")
                if self._closed:
                    raise psycopg.OperationalError("Pool de conexões encerrado.")
                if self._idle:
                    conn, last_used = self._idle.pop()
                else:
                    # Reservar antes de abrir permite fazer a E/S fora da trava.
                    self._size += 1
                    conn = None

            accepted = False
            try:
                if conn is None:
                    conn = self._factory()
                elif not self._reusable(conn, last_used):
                    continue
                with self._condition:
                    if self._closed:
                        raise psycopg.OperationalError("Pool de conexões encerrado.")
                    accepted = True
                    return conn
            finally:
                if not accepted:
                    self._discard(conn)

    def _release(self, conn: psycopg.Connection, discard: bool = False) -> None:
        kept = False
        try:
            if not discard and _is_idle(conn):
                with self._condition:
                    if not self._closed:
                        self._idle.append((conn, self._clock()))
                        kept = True
                        self._condition.notify()
        finally:
            if not kept:
                self._discard(conn)

    @contextmanager
    def connection(self) -> Iterator[psycopg.Connection]:
        conn = self._acquire()
        discard = False
        try:
            yield conn
            conn.commit()
        except psycopg.Error:
            discard = True
            try:
                if not conn.closed:
                    conn.rollback()
            except Exception:
                pass
            raise
        except BaseException:
            try:
                if not conn.closed:
                    conn.rollback()
            except Exception:
                discard = True
            raise
        finally:
            self._release(conn, discard=discard)

    def close(self) -> None:
        """Acorda quem aguarda e preserva as transações em curso até a devolução."""
        with self._condition:
            self._closed = True
            idle, self._idle = self._idle, []
            self._size -= len(idle)
            self._condition.notify_all()
        for conn, _ in idle:
            _safe_close(conn)


_pool_lock = threading.Lock()
_pool: ConnectionPool | None = None
_pool_url: str | None = None


def _get_pool() -> ConnectionPool:
    global _pool, _pool_url
    current_url = _database_url()
    with _pool_lock:
        if _pool is None or _pool_url != current_url:
            if _pool is not None:
                _pool.close()
            _pool = ConnectionPool(
                factory=connect,
                max_size=_env_int("DB_POOL_MAX_SIZE", DEFAULT_POOL_MAX_SIZE),
                timeout=_env_float("DB_POOL_TIMEOUT", DEFAULT_POOL_TIMEOUT),
                max_idle=_env_float("DB_POOL_MAX_IDLE", DEFAULT_POOL_MAX_IDLE),
            )
            _pool_url = current_url
        return _pool


@contextmanager
def get_connection() -> Iterator[psycopg.Connection]:
    """Obtém uma conexão transacional do pool e a devolve limpa ao final."""
    with _get_pool().connection() as conn:
        yield conn


def close_pool() -> None:
    """Encerra todas as conexões ociosas mantidas no pool."""
    global _pool, _pool_url
    with _pool_lock:
        if _pool is not None:
            _pool.close()
            _pool = None
            _pool_url = None


atexit.register(close_pool)


def initialize() -> None:
    """Garante que tabelas, índices e políticas de RLS existam no banco."""
    path = Path(__file__).resolve().parents[1] / "migrations" / "schema.sql"
    schema = path.read_text(encoding="utf-8")
    with connect() as db:
        db.execute(schema)
