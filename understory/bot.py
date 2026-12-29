"""Optional private-chat adapter. No request or exception bodies are logged."""

import asyncio
import io
import json
import logging
import os
from pathlib import Path
from time import time
from typing import TYPE_CHECKING

from aiogram import Bot, Dispatcher, F
from aiogram.types import (
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    WebAppInfo,
)
from fastapi import HTTPException

from .importer import MAX_BYTES

if TYPE_CHECKING:
    from .web.service import Store

NOTICE = (
    "Встроенные примеры синтетические. Загружайте только обезличенные данные. "
    "Маскирование неполное. Telegram отдельно обрабатывает отправленные сообщения и файлы."
)
BUTTONS = [
    ["Посмотреть пример", "Другой бизнес"],
    ["Свой диалог", "Загрузить файл"],
    ["Скачать CSV", "Удалить данные"],
]


def summary(report: dict) -> str:
    facts = report["mining"]
    parts = [f"Обращений — {facts['case_count']}. Сообщений — {facts['message_count']}."]
    if report["errors"]:
        parts.append(f"Исключено чатов — {len(report['errors'])}.")
    if facts["cards"]:
        card = facts["cards"][0]
        parts.extend([card["title"], card["summary"], card["caveat"], card["proposed_change"]])
    else:
        parts.append("Подтверждённых сигналов нет. Проверьте охват и ограничения.")
    return "\n\n".join(parts)


def link(path: str) -> InlineKeyboardMarkup | None:
    origin = os.getenv("PUBLIC_URL", "").rstrip("/")
    if not origin.startswith("https://"):
        return None
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Открыть отчёт", web_app=WebAppInfo(url=origin + path))]
        ]
    )


class Adapter:
    def __init__(self, store: "Store"):
        self.store = store
        self.pending: dict[str, tuple[str, list[str], float]] = {}
        self.retryable: dict[str, tuple[str, float]] = {}

    async def receive(self, message: Message) -> None:
        if not message.from_user or message.chat.type != "private":
            return
        owner = f"tg:{message.from_user.id}"
        self.pending = {k: v for k, v in self.pending.items() if v[2] > time()}
        self.retryable = {k: v for k, v in self.retryable.items() if v[1] > time()}
        try:
            await self._handle(message, owner)
        except HTTPException as exc:
            await message.answer(str(exc.detail))
        except Exception:
            logging.getLogger(__name__).warning('{"event":"bot_request_failed"}')
            await message.answer("Не удалось выполнить запрос. Повторите попытку в /start.")

    async def _handle(self, msg: Message, owner: str) -> None:
        text = (msg.text or "").strip()
        if text == "/start":
            await msg.answer(
                "Understory находит пропущенные обещания и повторные запросы.\n\n" + NOTICE,
                reply_markup=ReplyKeyboardMarkup(
                    keyboard=[[KeyboardButton(text=x) for x in row] for row in BUTTONS],
                    resize_keyboard=True,
                ),
            )
            return
        if text == "Удалить данные":
            self.pending.pop(owner, None)
            self.retryable.pop(owner, None)
            self.store.delete_all(owner)
            await msg.answer(
                "Импорты и отчёты удалены из Understory. История в Telegram управляется отдельно."
            )
            return
        if text == "Скачать CSV":
            await msg.answer_document(FSInputFile("fixtures/mixed-50.csv"), caption=NOTICE)
            return
        if text in ("Посмотреть пример", "Другой бизнес"):
            key = "mixed" if text == "Посмотреть пример" else "rental"
            path = Path(f"snapshots/{key}.json")
            if not path.exists():
                await msg.answer("Предрасчёт пока недоступен. Можно отправить собственный пример.")
                return
            report = json.loads(path.read_text())
            await msg.answer(
                f"Синтетический пример · {report['version']} · {report['created_at']}\n"
                + summary(report),
                reply_markup=link("/demo/" + key),
            )
            return
        if text in ("Загрузить файл", "Свой диалог"):
            await msg.answer(
                NOTICE
                + "\n\nПришлите CSV, TXT или JSON одного чата до 2 МиБ либо текст с префиксами «Клиент:» и «Оператор:»."
            )
            return
        if text == "/retry":
            if owner not in self.retryable:
                await msg.answer("Нет прерванного анализа. Пришлите обезличенные данные заново.")
                return
            run = self.store.retry(owner, self.retryable[owner][0])
            self.retryable.pop(owner, None)
            await self._follow(msg, owner, run)
            return
        if text and text.split(maxsplit=1)[0] == "/analyze":
            if owner not in self.pending:
                await msg.answer("Предпросмотр истёк. Пришлите обезличенные данные заново.")
                return
            iid, keys, _ = self.pending[owner]
            values = text.split()[1:]
            if len(values) != len(keys) or not set(values) <= {"agent", "customer"}:
                await msg.answer(
                    "После /analyze укажите customer или agent для каждого участника по порядку."
                )
                return
            run = self.store.start(owner, iid, dict(zip(keys, values, strict=True)))
            self.pending.pop(owner, None)
            await self._follow(msg, owner, run)
            return
        if msg.document:
            doc = msg.document
            kind = Path(doc.file_name or "").suffix[1:].lower()
            if kind not in ("csv", "txt", "json") or doc.file_size is None or doc.file_size > MAX_BYTES:
                await msg.answer("Нужен файл CSV, TXT или JSON до 2 МиБ.")
                return

            async def download() -> tuple[bytes, str]:
                buffer = io.BytesIO()
                await msg.bot.download(doc, destination=buffer)
                return buffer.getvalue(), kind

            imported = await self.store.upload(owner, download)
        else:
            imported = await self.store.upload(owner, text.encode(), "txt")
        preview = imported["preview"]
        keys = preview["participants"]
        self.pending[owner] = (imported["id"], keys, imported["expires_at"])
        lines = [
            NOTICE,
            f"Чатов — {preview['conversation_count']}. Сообщений — {preview['message_count']}.",
            *preview["warnings"],
        ]
        if keys:
            # No private data is echoed back to Telegram.
            lines.append(
                "Роли в порядке первого появления участников. Укажите customer или agent для каждого."
            )
            lines.append("/analyze " + " ".join(keys))
        else:
            lines.append("Проверьте роли отправителей в исходном файле. Подтвердить анализ — /analyze")
        await msg.answer("\n".join(lines))

    async def _follow(self, msg: Message, owner: str, run: dict) -> None:
        await msg.answer("Анализ запущен. Для остановки нажмите «Удалить данные».")
        while run["state"] in ("queued", "running"):
            await asyncio.sleep(2)
            run = self.store.status(owner, run["id"])
        if run["state"] == "failed":
            self.retryable[owner] = (run["id"], run["expires_at"])
            await msg.answer("Расчёт прерван. Повторить без загрузки файла — /retry.")
            return
        if run["state"] not in ("partial", "ready"):
            await msg.answer("Расчёт прерван. Загрузите диалог заново.")
            return
        report = self.store.report(owner, run["id"])
        await msg.answer(summary(report), reply_markup=link("/telegram/" + run["id"]))


async def poll(store: "Store") -> None:
    handler = Adapter(store)
    dispatcher = Dispatcher()
    dispatcher.message.register(handler.receive, F.chat.type == "private")
    # Suppress transport exceptions containing token-bearing Bot API URLs.
    logging.getLogger("aiogram").disabled = True
    logging.getLogger("aiogram.dispatcher").setLevel(logging.CRITICAL)
    async with Bot(os.environ["BOT_TOKEN"]) as bot:
        await dispatcher.start_polling(bot, handle_signals=False, close_bot_session=False)
