"""HTTP client for the zdSCADA-shaped historical API with retries and auth refresh."""

from __future__ import annotations

from dataclasses import dataclass
import email.utils
import random
import time
from typing import Any

import requests

from connector.config import ApiSettings, redact_text


class ApiError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class ChunkTooLargeError(ApiError):
    pass


@dataclass
class CallStats:
    tries: int = 0


def _parse_retry_after(value: str | None, now: float | None = None) -> float | None:
    if not value:
        return None
    raw = value.strip()
    try:
        return max(0.0, float(raw))
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        ref = now if now is not None else time.time()
        return max(0.0, dt.timestamp() - ref)
    except Exception:
        return None


class ZdScadaClient:
    def __init__(self, settings: ApiSettings, session: requests.Session | None = None, sleeper: Any = time.sleep, rng: random.Random | None = None) -> None:
        self.settings = settings
        self.session = session if session is not None else requests.Session()
        self.sleeper = sleeper
        self.rng = rng if rng is not None else random.Random()
        self._token: str | None = None

    def _secrets(self) -> tuple[str, ...]:
        vals = list(self.settings.secret_values())
        if self._token:
            vals.append(self._token)
        return tuple(vals)

    def _redact(self, text: str) -> str:
        return redact_text(text, self._secrets())

    def _compute_backoff(self, attempt: int, retry_after_header: str | None) -> float:
        retry_after = _parse_retry_after(retry_after_header)
        if retry_after is not None:
            return retry_after  # the server said how long, so obey it
        exp = min(self.settings.backoff_base_sec * (2 ** max(0, attempt - 1)), self.settings.backoff_max_sec)
        return exp + self.rng.uniform(0.0, min(0.25 * exp, 0.5))

    def _send(self, method: str, path: str, what: str, stats: CallStats | None = None, **kwargs: Any) -> requests.Response:
        """Send one request, retrying timeouts, lost connections, 429 and 5xx. Returns any other reply."""
        attempt = 0
        while True:
            attempt += 1
            if stats is not None:
                stats.tries += 1
            wait_header, code = None, None
            try:
                resp = self.session.request(method, f"{self.settings.base_url}{path}", timeout=self.settings.timeout_sec, **kwargs)
                code, wait_header = resp.status_code, resp.headers.get("Retry-After")
                if code != 429 and code < 500:
                    return resp
                problem = f"status {code}"
            except (requests.Timeout, requests.ConnectionError) as exc:
                problem = type(exc).__name__  # its full text holds the URL, and login carries the password there
            if attempt > self.settings.max_retries:
                raise ApiError(f"{what} failed after {attempt} tries ({problem})", status_code=code) from None
            self.sleeper(self._compute_backoff(attempt, wait_header))

    def login(self) -> str:
        params = {"username": self.settings.username, "password": self.settings.password, "companyId": self.settings.company_id}
        resp = self._send("POST", "/zdapi/auth/login", "Login", params=params)
        if resp.status_code != 200:
            raise ApiError(f"Login failed with status {resp.status_code}", status_code=resp.status_code)
        token = resp.json().get("token")
        if not token:
            raise ApiError("Login response missing token")
        self._token = str(token)
        return self._token

    def _request(self, method: str, path: str, stats: CallStats | None = None, **kwargs: Any) -> requests.Response:
        relogged = False
        while True:
            if self._token is None:
                self.login()
            headers = {"Authorization": f"Bearer {self._token}"}
            resp = self._send(method, path, f"{method} {path}", stats, headers=headers, **kwargs)
            code = resp.status_code
            if code == 200:
                return resp
            if code == 401 and not relogged:
                relogged, self._token = True, None
                continue
            if code == 413:
                raise ChunkTooLargeError(f"{method} {path} returned 413", status_code=413)
            raise ApiError(f"{method} {path} refused with status {code}: {self._redact(resp.text[:200])}", status_code=code)

    def list_devices(self, stats: CallStats | None = None):
        resp = self._request("GET", "/zdapi/search/device", params={"companyId": self.settings.company_id}, stats=stats)
        devices = resp.json().get("devices")
        if not isinstance(devices, list):
            raise ApiError("Device list response missing 'devices' list")
        return devices

    def log_query(self, body, *, export_type="JSON", stats=None):
        resp = self._request("POST", "/zdapi/log/logQuery", params={"companyId": self.settings.company_id, "exportType": export_type}, json=body, stats=stats)
        payload = resp.json()
        if not isinstance(payload, dict) or "rows" not in payload:
            raise ApiError("logQuery JSON response missing 'rows'")
        return payload
