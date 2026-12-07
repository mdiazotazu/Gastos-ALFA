from __future__ import annotations

import logging

from .bot import build_application
from .config import load_settings
from .storage import build_store


def build_persistence(settings, store):
    if not settings.uses_supabase:
        return None
    from .persistence import SupabasePersistence

    return SupabasePersistence(store.client)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = load_settings()
    store = build_store(settings)
    application = build_application(settings, store, build_persistence(settings, store))
    application.run_polling()


if __name__ == "__main__":
    main()
