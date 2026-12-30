"""Per-request display language. Never translate or infer identifiers for grouping."""

import json
import re
from contextvars import ContextVar
from pathlib import Path
from urllib.parse import urlencode

DEFAULT_LANGUAGE = "en"
LANG = ContextVar("language", default=DEFAULT_LANGUAGE)
COOKIE = "understory-language"
ROOT = Path(__file__).parent
LABELS = {lang: json.loads((ROOT / f"{lang}.json").read_text()) for lang in ("ru", "en")}
TERMS = json.loads((ROOT / "terms.json").read_text())
MESSAGES = json.loads((ROOT / "messages.en.json").read_text())


def t(ru: str, en: str) -> str:
    return en if LANG.get() == "en" else ru


def language_link(request, lang: str) -> str:
    params = request.query_params
    state = {
        k: params[k]
        for k in ("chat", "case", "process", "activity")
        if k in params and params[k].isdecimal()
    }
    if params.get("view") in ("chat", "actions"):
        state["view"] = params["view"]
    return "?" + urlencode({**state, "lang": lang})


def message(text: str) -> str:
    """Translate service-owned copy only, never user input or model output."""
    return english(text) if LANG.get() == "en" else text


def english(text: str) -> str:
    if text in MESSAGES:
        return MESSAGES[text]
    for pattern, template in (
        (
            r"Строка (\d+) должна начинаться с роли и двоеточия\.",
            "Start line {} with a role and a colon.",
        ),
        (r"Проверьте число столбцов в строке (\d+)\.", "Check the column count on line {}."),
        (
            r"Исключены чаты с конфликтом ID сообщений — (\d+)\.",
            "Chats excluded due to conflicting message IDs — {}.",
        ),
    ):
        if matched := re.fullmatch(pattern, text):
            return template.format(matched[1])
    return text


def _title(text: str) -> str:
    return text[:1].upper() + text[1:]


def label(key: str) -> str:
    """Closed UI vocabulary (roles, states, validation errors)."""
    return LABELS[LANG.get()].get(key, _title(key.replace("_", " ")))


def term(key: str) -> str:
    """Open process and object vocabulary, kept separate from UI states."""
    forms = TERMS["objects"].get(key)
    if forms:
        return t(forms[0], _title(forms[2]))
    return _title(key.replace("_", " "))


def phrase(act: str, obj: str | None = None) -> str:
    """Action noun, with an optional object. Unknown keys keep their original wording."""
    forms = TERMS["actions"].get(act)
    noun = t(forms[0], forms[1]) if forms else _title(act.replace("_", " "))
    if obj is None:
        return noun
    if obj in ("unknown", ""):
        return noun + t(" · объект не определён", " · unspecified object")
    if not forms or act in (
        "other",
        "promise_update",
        "reminder",
        "report_resolution",
        "announce_handoff",
    ):
        return f"{noun} · {term(obj)}"
    obj_forms = TERMS["objects"].get(obj)
    if LANG.get() == "en":
        return forms[2] + " " + (obj_forms[2] if obj_forms else obj.replace("_", " "))
    if obj_forms and obj_forms[1]:
        return f"{noun} {obj_forms[1]}"
    return f"{noun} «{obj.replace('_', ' ')}»"
