"""Локальный mock-шлюз корпоративного транспорта (aiohttp) для smoke-проверки.

Запуск:
    python scripts/corp_mock.py --port 8099 --user-id 5232862031 --text "/start"

Эндпоинты (контракт CORP_PROTOCOL=gateway):
    POST /api/messages/send  -> печатает JSON, отвечает {"ok": true}
    POST /api/messages/edit  -> печатает JSON, отвечает {"ok": true}
    GET  /api/updates        -> отдаёт заранее подготовленное событие один раз, затем 204
"""
from __future__ import annotations

import argparse
from collections import deque
import json
from typing import Iterable

from aiohttp import web


def create_app(
    events: Iterable[dict] | None = None,
    *,
    token: str = "",
) -> web.Application:
    queue: deque[dict] = deque(events or [])
    recorded: dict[str, list[dict]] = {"send": [], "edit": []}

    def _authorized(request: web.Request) -> bool:
        if not token:
            return True
        return request.headers.get("Authorization") == f"Bearer {token}"

    async def handle_send(request: web.Request) -> web.Response:
        if not _authorized(request):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        payload = await request.json()
        recorded["send"].append(payload)
        print("[corp_mock] SEND:", json.dumps(payload, ensure_ascii=False), flush=True)
        return web.json_response({"ok": True})

    async def handle_edit(request: web.Request) -> web.Response:
        if not _authorized(request):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        payload = await request.json()
        recorded["edit"].append(payload)
        print("[corp_mock] EDIT:", json.dumps(payload, ensure_ascii=False), flush=True)
        return web.json_response({"ok": True})

    async def handle_updates(request: web.Request) -> web.Response:
        if not _authorized(request):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        if not queue:
            return web.Response(status=204)
        event = queue.popleft()
        print("[corp_mock] UPDATE:", json.dumps(event, ensure_ascii=False), flush=True)
        return web.json_response(event)

    app = web.Application()
    app["recorded"] = recorded
    app["events"] = queue
    app.router.add_post("/api/messages/send", handle_send)
    app.router.add_post("/api/messages/edit", handle_edit)
    app.router.add_get("/api/updates", handle_updates)
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Mock HTTP gateway for corporate bot smoke")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--user-id", type=int, default=5232862031,
                        help="messenger_id пользователя из БД (по умолчанию Студент 1 из seed_demo)")
    parser.add_argument("--text", default="/start", help="Текст входящего события")
    parser.add_argument("--token", default="", help="Опциональный Bearer-токен для проверки")
    args = parser.parse_args()

    initial_event = {
        "user_id": args.user_id,
        "chat_id": args.user_id,
        "message_id": 1,
        "text": args.text,
    }
    print(
        f"[corp_mock] listening on http://{args.host}:{args.port} "
        f"(queued 1 update for user_id={args.user_id}: {args.text!r})",
        flush=True,
    )
    web.run_app(create_app([initial_event], token=args.token), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
