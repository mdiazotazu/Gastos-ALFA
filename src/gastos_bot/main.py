from __future__ import annotations

import logging

from .bot import build_application
from .config import load_settings
from .storage import ExpenseStore


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = load_settings()
    store = ExpenseStore(settings.database_path)
    application = build_application(settings, store)
    application.run_polling()


if __name__ == "__main__":
    main()
