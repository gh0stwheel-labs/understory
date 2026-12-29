"""Per-process, expiring owner sessions and synchronizer tokens."""

import os
import secrets
from dataclasses import dataclass, field
from time import time
from urllib.parse import parse_qsl

from fastapi import HTTPException, Request, Response

COOKIE = "__Host-understory"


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

    def issue(self, request: Request, response: Response, owner: str | None = None) -> Session:
        self.cleanup()
        key = request.cookies.get(COOKIE, "")
        if owner is None and key in self.active:
            session = self.active[key]
        else:
            if len(self.active) >= 4096:
                raise HTTPException(429, "Слишком много активных сессий. Повторите позже.")
            self.active.pop(key, None)
            key = secrets.token_urlsafe(32)
            session = Session(owner or secrets.token_urlsafe(32), time() + self.ttl)
            self.active[key] = session
        session.expires_at = time() + self.ttl
        response.set_cookie(COOKIE, key, secure=True, httponly=True, samesite="lax", max_age=self.ttl)
        return session

    def owner(self, request: Request) -> str:
        session = self.active.get(request.cookies.get(COOKIE, ""))
        if not session or session.expires_at <= time():
            raise HTTPException(401, "Сессия истекла. Загрузите переписку заново.")
        if request.method != "GET":
            provided = request.headers.get("X-CSRF-Token", "").encode()
            if not secrets.compare_digest(session.csrf.encode(), provided):
                raise HTTPException(403, "Не удалось подтвердить запрос. Обновите страницу.")
        return session.owner

    def limit(self, request: Request) -> None:
        key = request.client.host if request.client else ""
        now = time()
        until, count = self.rates.get(key, (0, 0))
        if until <= now:
            until, count = now + 60, 0
        if count >= 60:
            raise HTTPException(429, "Слишком много запросов. Подождите минуту.")
        self.rates[key] = (until, count + 1)


def telegram_owner(init_data: str) -> str:
    from aiogram.utils.web_app import safe_parse_webapp_init_data

    token = os.getenv("BOT_TOKEN")
    failure = HTTPException(401, "Откройте отчёт снова из личного чата с ботом.")
    if not token:
        raise failure
    try:
        fields = [key for key, _ in parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)]
        if len(set(fields)) != len(fields):
            raise failure
        identity = safe_parse_webapp_init_data(token=token, init_data=init_data)
        if not identity.user or not 0 <= time() - identity.auth_date.timestamp() <= 300:
            raise failure
        return f"tg:{identity.user.id}"
    except (ValueError, TypeError, KeyError, OverflowError):
        raise failure from None
