"""HTTP-точка входа для официальных событий imbot.v2."""
from aiohttp import web


def create_app(adapter):
    app = web.Application(client_max_size=64 * 1024)
    app.router.add_post("/corp/webhook", adapter.receive)
    return app
