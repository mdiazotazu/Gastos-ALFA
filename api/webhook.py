"""Funcion de Vercel que recibe los mensajes de Telegram (webhook)."""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gastos_bot.config import load_settings  # noqa: E402
from gastos_bot.webhook import SECRET_HEADER, is_authorized, process_update  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("gastos_bot.vercel")


class handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self._reply(200, "gastos-bot ok")

    def do_POST(self) -> None:
        settings = load_settings()
        if not is_authorized(settings, self.headers.get(SECRET_HEADER)):
            self._reply(403, "forbidden")
            return

        try:
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length) or b"{}")
            asyncio.run(process_update(payload, settings))
        except Exception:
            # Se responde 200 igual: con otro codigo Telegram reenvia el mismo
            # mensaje y un gasto podria guardarse dos veces.
            logger.exception("Fallo al procesar el mensaje de Telegram")
        self._reply(200, "ok")

    def _reply(self, status: int, body: str) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
