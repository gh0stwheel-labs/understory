from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from understory.bot import Adapter, link


def message(text, kind="private"):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=41),
        chat=SimpleNamespace(type=kind),
        document=None,
        text=text,
        answer=AsyncMock(),
        answer_document=AsyncMock(),
    )


async def test_private_start_and_delete():
    store = Mock()
    bot = Adapter(store)
    group = message("/start", "group")
    await bot.receive(group)
    group.answer.assert_not_called()
    start = message("/start")
    await bot.receive(start)
    assert "обезличенные" in start.answer.call_args.args[0]
    await bot.receive(message("Удалить данные"))
    store.delete_all.assert_called_once_with("tg:41")


async def test_roles_are_explicit_and_never_echo_text(monkeypatch):
    monkeypatch.setenv("PUBLIC_URL", "https://support.example")
    store = Mock()
    store.upload = AsyncMock()
    store.upload.return_value = dict(
        id="preview",
        expires_at=9999999999,
        preview=dict(participants=["p1", "p2"], conversation_count=1, message_count=2, warnings=[]),
    )
    store.start.return_value = dict(id="run", state="ready")
    store.report.return_value = dict(mining=dict(case_count=1, message_count=2, cards=[]), errors=[])
    bot = Adapter(store)
    source = message("customer: SECRET")
    await bot.receive(source)
    assert "SECRET" not in source.answer.call_args.args[0]
    await bot.receive(message("/analyze"))
    store.start.assert_not_called()
    confirmed = message("/analyze customer agent")
    await bot.receive(confirmed)
    store.start.assert_called_once_with("tg:41", "preview", {"p1": "customer", "p2": "agent"})
    assert confirmed.answer.call_args.kwargs["reply_markup"] == link("/telegram/run")


async def test_bot_csv_and_no_token_url(monkeypatch):
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    assert link("/demo") is None
    msg = message("Скачать CSV")
    await Adapter(Mock()).receive(msg)
    msg.answer_document.assert_called_once()
