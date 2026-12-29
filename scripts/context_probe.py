"""Measure whole-input capacity on a length stressor, not a quality evaluation."""

import json
from pathlib import Path

import httpx

from understory.importer import parse
from understory.model import CONFIG, VERSION, endpoint, request_messages

base = parse(Path("fixtures/mixed-50.csv").read_bytes(), "csv")["chats"][0]["messages"]
out = []
with httpx.Client(base_url=endpoint(), trust_env=False, timeout=120) as client:
    props = client.get("/props").raise_for_status().json()
    context = props["default_generation_settings"]["n_ctx"]
    for copies in (1, 2, 4):
        msgs = []
        for group in range(copies):
            off = group * len(base)
            for msg in base:
                parent = msg["reply_to"]
                msgs.append({**msg, "m": msg["m"] + off, "reply_to": parent + off if parent else None})
        template = (
            client.post(
                "/apply-template", json={"messages": request_messages(msgs, [], None, False, "")}
            )
            .raise_for_status()
            .json()
        )
        tokens = (
            client.post(
                "/tokenize",
                json={"content": template["prompt"], "parse_special": True, "add_special": True},
            )
            .raise_for_status()
            .json()["tokens"]
        )
        out.append(
            dict(
                messages=len(msgs),
                input_tokens=len(tokens),
                context=context,
                room_for_reserve=len(tokens) + CONFIG["max_output_tokens_initial"] <= context,
            )
        )
print(
    json.dumps(
        dict(
            version=VERSION,
            server=props["build_info"],
            fixture="repeated_mixed_tokenizer_only",
            rows=out,
        ),
        indent=2,
    )
)
