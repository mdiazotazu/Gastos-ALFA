"""Conecta el bot de Telegram con la URL publicada en Vercel.

Uso: python -m gastos_bot.webhook_setup https://tu-proyecto.vercel.app
"""
from __future__ import annotations

import sys

import httpx

from .config import load_settings


def main() -> None:
    if len(sys.argv) != 2 or not sys.argv[1].startswith("https://"):
        raise SystemExit("Uso: python -m gastos_bot.webhook_setup https://tu-proyecto.vercel.app")

    settings = load_settings()
    if not settings.webhook_secret:
        raise SystemExit("Falta TELEGRAM_WEBHOOK_SECRET en .env")

    webhook_url = sys.argv[1].rstrip("/") + "/api/webhook"
    response = httpx.post(
        f"https://api.telegram.org/bot{settings.telegram_bot_token}/setWebhook",
        json={
            "url": webhook_url,
            "secret_token": settings.webhook_secret,
            "allowed_updates": ["message"],
            "drop_pending_updates": True,
        },
        timeout=20.0,
    )
    result = response.json()
    if not result.get("ok"):
        raise SystemExit(f"Telegram rechazo el webhook: {result.get('description')}")
    print(f"Webhook configurado: {webhook_url}")


if __name__ == "__main__":
    main()
