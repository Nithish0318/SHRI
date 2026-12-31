"""Explicit synthetic model checks. Never send desktop data during discovery."""

from __future__ import annotations

import base64
import json
import secrets
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage


def adapt(payload: dict[str, Any], protocol: str) -> dict[str, Any]:
    if protocol == "Chat Completions":
        return payload
    body = payload.copy()
    body["input"] = body.pop("messages")
    body["store"] = False
    for msg in body["input"]:
        if isinstance(msg["content"], list):
            msg["content"] = [
                {"type": "input_text", "text": c["text"]}
                if "text" in c
                else {"type": "input_image", "image_url": c["image_url"]["url"]}
                for c in msg["content"]
            ]
    if "tools" in body:
        body["tools"] = [{"type": "function", **t["function"]} for t in body["tools"]]
    return body


def parse_response(lines: list[str]) -> dict[str, Any]:
    events = [
        json.loads(item[5:])
        for item in lines
        if item.startswith("data:") and item[5:].strip() != "[DONE]"
    ]
    obj = events[-1].get("response", {}) if events else json.loads("".join(lines))
    if obj.get("status") != "completed":
        raise ValueError("Incomplete response")
    msg = {
        "content": "".join(
            c["text"]
            for i in obj["output"]
            for c in i.get("content", [])
            if c.get("type") == "output_text"
        ),
        "tool_calls": [{"function": i} for i in obj["output"] if i.get("type") == "function_call"],
    }
    return {"choices": [{"message": msg}]}


def image_content(text: str, data: bytes) -> list[dict[str, Any]]:
    mime = "png" if data.startswith(b"\x89PNG") else "jpeg"
    url = f"data:image/{mime};base64," + base64.b64encode(data).decode()
    return [{"type": "text", "text": text}, {"type": "image_url", "image_url": {"url": url}}]


def probe(
    model: str, protocol: str, send: Callable[[dict[str, Any]], tuple[str, list[str]]]
) -> set[str]:
    passed = set()
    color = secrets.choice(["red", "blue", "green", "yellow", "purple"])
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img = QImage(64, 64, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    img.save(buf, "PNG")  # type: ignore[call-overload]  # Qt runtime expects str
    for key, content in [
        ("text", "Reply OK"),
        ("stream", "Reply OK"),
        ("tools", "Call probe with no arguments."),
        ("image", image_content("What color is this? Reply one word.", bytes(buf.data().data()))),
    ]:
        body: dict[str, Any] = {
            "model": model,
            "messages": [dict(role="user", content=content)],
            "stream": key == "stream",
        }
        if key == "tools":
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": "probe",
                        "parameters": {"type": "object", "properties": {}},
                    },
                }
            ]
        try:
            mime, lines = send(adapt(body, protocol))
            if key == "stream":
                if "text/event-stream" not in mime:
                    continue
                events = [
                    json.loads(item[5:])
                    for item in lines
                    if item.startswith("data:") and item[5:].strip() != "[DONE]"
                ]
                if not any(
                    e.get("type") == "response.output_text.delta"
                    and e.get("delta")
                    or any(c.get("delta", {}).get("content") for c in e.get("choices", []))
                    for e in events
                ):
                    continue
            else:
                obj = (
                    parse_response(lines) if protocol == "Responses" else json.loads("".join(lines))
                )
                msg = obj["choices"][0]["message"]
                if key == "tools":
                    fn = msg["tool_calls"][0]["function"]
                    if fn["name"] != "probe" or json.loads(fn["arguments"]) != {}:
                        continue
                elif (
                    not msg["content"].strip()
                    or key == "image"
                    and color not in msg["content"].lower().split(".")[0].split()
                ):
                    continue
            passed.add(key)
        except Exception:
            continue
    return passed
