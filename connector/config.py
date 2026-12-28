"""Configuration, URL validation, and secret redaction for the SCADA connector."""

from __future__ import annotations

from dataclasses import dataclass
import os
import re
from urllib.parse import quote, urlsplit

_ALLOWED_HTTP_HOSTS = {"127.0.0.1", "localhost", "::1"}
_URL_QUERY_RE = re.compile(r"((?:https?:/)?/[^\s?#]+)\?[^\s#]*", re.IGNORECASE)  # full URLs and bare paths


def validate_base_url(url: str) -> str:
    """Validate API base URL: allow https anywhere, http only for loopback hosts."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("Base URL must be a non-empty string")
    parsed = urlsplit(url.strip())
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if not host:
        raise ValueError(f"Base URL missing host: {url!r}")
    if scheme == "https":
        return url.strip().rstrip("/")
    if scheme == "http":
        if host not in _ALLOWED_HTTP_HOSTS:
            raise ValueError(f"Insecure http base URL not allowed for host {host!r}")
        return url.strip().rstrip("/")
    raise ValueError(f"Unsupported URL scheme {scheme!r} in base URL")


def redact_text(text: str, secrets: tuple[str, ...] | list[str]) -> str:
    """Redact secret values (and URL-encoded forms) and strip query strings from URLs."""
    if not text:
        return text
    redacted = _URL_QUERY_RE.sub(r"\1", text)
    candidates: list[str] = []
    for secret in secrets:
        if not secret:
            continue
        candidates.append(secret)
        encoded_plus = quote(secret, safe="")
        if encoded_plus and encoded_plus != secret:
            candidates.append(encoded_plus)
        encoded_space = quote(secret, safe="").replace("%20", "+")
        if encoded_space and encoded_space not in candidates:
            candidates.append(encoded_space)
    for secret in sorted(set(candidates), key=len, reverse=True):
        redacted = redacted.replace(secret, "***")
    return redacted


@dataclass(frozen=True)
class ApiSettings:
    base_url: str
    username: str
    password: str
    company_id: str
    timeout_sec: float = 60.0
    max_retries: int = 5
    backoff_base_sec: float = 1.0
    backoff_max_sec: float = 30.0
    chunk_days: int = 7

    def __post_init__(self) -> None:
        normalized = validate_base_url(self.base_url)
        object.__setattr__(self, "base_url", normalized)
        if self.chunk_days <= 0:
            raise ValueError("chunk_days must be positive")
        if self.timeout_sec <= 0:
            raise ValueError("timeout_sec must be positive")
        if self.max_retries < 0:
            raise ValueError("max_retries must be non-negative")

    def __repr__(self) -> str:
        return (
            f"ApiSettings(base_url={self.base_url!r}, username={self.username!r}, "
            f"password='***', company_id={self.company_id!r}, timeout_sec={self.timeout_sec!r}, "
            f"max_retries={self.max_retries!r}, backoff_base_sec={self.backoff_base_sec!r}, "
            f"backoff_max_sec={self.backoff_max_sec!r}, chunk_days={self.chunk_days!r})"
        )

    def secret_values(self) -> tuple[str, ...]:
        return (self.password,)

    @classmethod
    def from_env(cls) -> ApiSettings:
        base_url = os.environ.get("API_BASE_URL", "http://127.0.0.1:8000").strip().rstrip("/")
        username = os.environ.get("API_USER", "demo")
        password = os.environ.get("API_PASS", "demo")
        company_id = os.environ.get("API_COMPANY", "000")
        return cls(
            base_url=base_url,
            username=username,
            password=password,
            company_id=company_id,
        )
