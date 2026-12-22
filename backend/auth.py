"""Sessões, limites de acesso e validação de credenciais do Centro."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import hashlib
import secrets
import threading
import time
from typing import Any, Callable

from backend.config import (
    MAX_DEPARTMENT_LENGTH,
    MAX_PASSWORD_LENGTH,
    MAX_SESSIONS,
    MAX_USERNAME_LENGTH,
    MIN_PASSWORD_LENGTH,
    PBKDF2_ITERATIONS,
    SESSION_TIMEOUT,
)


def user_profile(name: str, role: str, department: str | None) -> dict[str, str]:
    """Contas antigas ou criadas pelo terminal podem ainda não ter setor."""
    return {"nome": name, "setor": department or "", "cargo": role}


@dataclass(frozen=True, slots=True)
class Session:
    """Identidade vinculada à versão das credenciais verificadas no login."""

    name: str
    auth_version: int

    def profile(self, db: Any, *, for_share: bool = False) -> dict[str, str] | None:
        """Confere a versão no banco, na própria transação da operação protegida."""
        query = "SELECT cargo, setor FROM usuarios WHERE nome = %s AND auth_version = %s"
        if for_share:
            query += " FOR SHARE"
        row = db.execute(query, (self.name, self.auth_version)).fetchone()
        return user_profile(self.name, *row) if row else None

    def role(self, db: Any, *, for_share: bool = False) -> str | None:
        profile = self.profile(db, for_share=for_share)
        return profile["cargo"] if profile else None


class SessionStore:
    """Armazenamento thread-safe de sessões em memória com expiração e limite."""

    def __init__(
        self,
        timeout: float = SESSION_TIMEOUT,
        max_sessions: int = MAX_SESSIONS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._timeout = timeout
        self._max_sessions = max(1, max_sessions)
        self._clock = clock
        self._lock = threading.Lock()
        self._sessions: dict[str, tuple[Session, float]] = {}

    def _prune_locked(self, now: float) -> None:
        expired = [
            token
            for token, (_, activity) in self._sessions.items()
            if now - activity >= self._timeout
        ]
        for token in expired:
            self._sessions.pop(token, None)

    def create(self, session: Session, replace_token: str | None = None) -> str:
        now = self._clock()
        token = secrets.token_urlsafe(32)
        with self._lock:
            if replace_token:
                self._sessions.pop(replace_token, None)
            self._prune_locked(now)
            if len(self._sessions) >= self._max_sessions:
                oldest = min(
                    self._sessions.items(), key=lambda item: item[1][1]
                )[0]
                self._sessions.pop(oldest, None)
            self._sessions[token] = (session, now)
        return token

    def get(self, token: str, refresh: bool = False) -> Session | None:
        if not token:
            return None
        now = self._clock()
        with self._lock:
            record = self._sessions.get(token)
            if not record:
                return None
            session, activity = record
            if now - activity >= self._timeout:
                self._sessions.pop(token, None)
                return None
            if refresh:
                self._sessions[token] = (session, now)
            return session

    def delete(self, token: str | None) -> None:
        if not token:
            return
        with self._lock:
            self._sessions.pop(token, None)

    def revoke_user(self, name: str) -> None:
        with self._lock:
            tokens = [
                token
                for token, (session, _) in self._sessions.items()
                if session.name == name
            ]
            for token in tokens:
                self._sessions.pop(token, None)

    def clear(self) -> None:
        with self._lock:
            self._sessions.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._sessions)


class RateLimiter:
    """Limitador thread-safe de janela deslizante em memória."""

    def __init__(
        self,
        max_requests: int,
        window_seconds: float,
        max_keys: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_requests = max(1, max_requests)
        self._window = max(1.0, window_seconds)
        self._max_keys = max(10, max_keys)
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def allow(self, key: str) -> tuple[bool, int]:
        now = self._clock()
        cutoff = now - self._window
        with self._lock:
            if len(self._buckets) >= self._max_keys and key not in self._buckets:
                self._prune_locked(cutoff)
            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self._max_requests:
                retry_after = max(1, int(self._window - (now - bucket[0])) + 1)
                return False, retry_after
            bucket.append(now)
            return True, 0

    def _prune_locked(self, cutoff: float) -> None:
        stale_keys = [
            k for k, q in self._buckets.items() if not q or q[-1] <= cutoff
        ]
        for k in stale_keys:
            self._buckets.pop(k, None)
        if len(self._buckets) >= self._max_keys:
            self._buckets.clear()

    def clear(self) -> None:
        with self._lock:
            self._buckets.clear()


SESSIONS = SessionStore()
LOGIN_LIMITER = RateLimiter(max_requests=15, window_seconds=60.0)
REGISTER_LIMITER = RateLimiter(max_requests=5, window_seconds=15 * 60)
API_LIMITER = RateLimiter(max_requests=180, window_seconds=60.0)


def password_hash(password: str, salt: bytes) -> bytes:
    """Deriva o hash seguro da senha via PBKDF2-HMAC-SHA256."""
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS
    )


def has_control_chars(value: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def validate_username(name: Any) -> str:
    """Valida e normaliza nome de usuário (1 a 100 chars, sem caracteres de controle)."""
    if not isinstance(name, str) or has_control_chars(name):
        raise ValueError("Informe um nome de usuário válido.")
    clean_name = name.strip()
    if not clean_name or len(clean_name) > MAX_USERNAME_LENGTH:
        raise ValueError("Informe um nome de usuário válido.")
    return clean_name


def validate_department(value: Any) -> str:
    """Valida o setor obrigatório nos dois formulários de cadastro."""
    if not isinstance(value, str) or not value.isprintable():
        raise ValueError("Informe um setor válido.")
    department = value.strip()
    if not department or len(department) > MAX_DEPARTMENT_LENGTH:
        raise ValueError(f"Informe um setor de até {MAX_DEPARTMENT_LENGTH} caracteres.")
    return department


def validate_new_password(password: Any) -> str:
    """Valida senha para cadastro ou redefinição (8 a 256 chars, não só espaços)."""
    if not isinstance(password, str):
        raise ValueError("Informe uma senha válida.")
    if len(password) < MIN_PASSWORD_LENGTH or not password.strip():
        raise ValueError(
            f"A senha deve ter pelo menos {MIN_PASSWORD_LENGTH} caracteres."
        )
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValueError(
            f"A senha deve ter no máximo {MAX_PASSWORD_LENGTH} caracteres."
        )
    return password


def validate_credentials(name: str, password: str) -> str:
    """Valida nome de usuário e nova senha para criação/redefinição."""
    clean_name = validate_username(name)
    validate_new_password(password)
    return clean_name
