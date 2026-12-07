from __future__ import annotations

import hmac
import logging
from typing import Any

from telegram import Update

from .bot import build_application
from .config import Settings, load_settings
from .main import build_persistence
from .storage import build_store


logger = logging.getLogger(__name__)

SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"


def is_authorized(settings: Settings, received_secret: str | None) -> bool:
    """Telegram reenvia el secreto configurado en setWebhook en cada llamada."""
    if not settings.webhook_secret:
        return False
    return hmac.compare_digest(settings.webhook_secret, received_secret or "")


async def process_update(payload: dict[str, Any], settings: Settings | None = None) -> None:
    """Procesa un mensaje de Telegram de principio a fin.

    Cada llamada arma la aplicacion, carga el estado guardado, atiende el
    mensaje y vuelve a guardar el estado, porque en Vercel no queda nada en
    memoria entre un mensaje y el siguiente.
    """
    settings = settings or load_settings()
    store = build_store(settings)
    application = build_application(settings, store, build_persistence(settings, store))
    await application.initialize()
    try:
        update = Update.de_json(payload, application.bot)
        await application.process_update(update)
        await application.update_persistence()
    finally:
        await application.shutdown()
