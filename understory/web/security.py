"""Per-process, expiring owner sessions and synchronizer tokens."""

import ipaddress
import secrets
from dataclasses import dataclass, field
from time import time

from fastapi import HTTPException, Request, Response

COOKIE = "__Host-understory"


def client_key(request: Request) -> str:
    """Quota key of the peer. One IPv6 /64 is one subscriber, not 2**64 clients."""
    host = request.client.host if request.client else ""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    if address.version == 6 and not address.ipv4_mapped:
        return str(ipaddress.ip_network((address, 64), strict=False))
    return host


@dataclass
class Session:
    owner: str
    expires_at: float
    csrf: str = field(default_factory=lambda: secrets.token_urlsafe(32))


class Sessions:
    def __init__(self, ttl: int):
        self.ttl = ttl
        self.active: dict[str, Session] = {}
        self.rates: dict[str, tuple[float, int]] = {}

    def cleanup(self) -> None:
        now = time()
        self.active = {k: v for k, v in self.active.items() if v.expires_at > now}
        self.rates = {k: v for k, v in self.rates.items() if v[0] > now}

    def issue(self, request: Request, response: Response) -> Session:
        self.cleanup()
        key = request.cookies.get(COOKIE, "")
        if key in self.active:
            session = self.active[key]
        else:
            if len(self.active) >= 4096:
                raise HTTPException(429, "Слишком много активных сессий. Повторите позже.")
            key = secrets.token_urlsafe(32)
            session = Session(secrets.token_urlsafe(32), time() + self.ttl)
            self.active[key] = session
        session.expires_at = time() + self.ttl
        response.set_cookie(COOKIE, key, secure=True, httponly=True, samesite="lax", max_age=self.ttl)
        return session

    def owner(self, request: Request) -> str:
        session = self.active.get(request.cookies.get(COOKIE, ""))
        if not session or session.expires_at <= time():
            raise HTTPException(401, "Сессия истекла. Загрузите чаты заново.")
        if request.method != "GET":
            provided = request.headers.get("X-CSRF-Token", "").encode()
            if not secrets.compare_digest(session.csrf.encode(), provided):
                raise HTTPException(403, "Не удалось подтвердить запрос. Обновите страницу.")
        return session.owner

    def limit(self, request: Request) -> None:
        key = client_key(request)
        now = time()
        until, count = self.rates.get(key, (0, 0))
        if until <= now:
            until, count = now + 60, 0
        if count >= 60:
            raise HTTPException(429, "Слишком много запросов. Подождите минуту.")
        self.rates[key] = (until, count + 1)
