from __future__ import annotations

import copy
from datetime import datetime, timezone
from typing import Any

from telegram.ext import BasePersistence, PersistenceInput

from .supabase_store import SupabaseClient


class SupabasePersistence(BasePersistence):
    """Guarda context.user_data en la tabla bot_state de Supabase.

    Sin esto, en Vercel cada mensaje arranca sin memoria y el bot olvida
    el gasto pendiente, el modo edicion y la confirmacion de /deleteall.
    """

    def __init__(self, client: SupabaseClient) -> None:
        super().__init__(
            store_data=PersistenceInput(user_data=True, chat_data=False, bot_data=False, callback_data=False),
            update_interval=3600,
        )
        self.client = client
        self._saved: dict[int, dict[str, Any]] = {}

    async def get_user_data(self) -> dict[int, dict[str, Any]]:
        rows = self.client.request("GET", "bot_state", params={"select": "user_id,data"}) or []
        self._saved = {int(row["user_id"]): dict(row["data"] or {}) for row in rows}
        return copy.deepcopy(self._saved)

    async def update_user_data(self, user_id: int, data: dict[str, Any]) -> None:
        if self._saved.get(user_id) == data:
            return
        if not data:
            await self.drop_user_data(user_id)
            return
        self.client.request(
            "POST",
            "bot_state",
            json={
                "user_id": user_id,
                "data": data,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
            prefer="resolution=merge-duplicates,return=minimal",
        )
        self._saved[user_id] = copy.deepcopy(data)

    async def drop_user_data(self, user_id: int) -> None:
        if user_id not in self._saved:
            return
        self.client.request("DELETE", "bot_state", params={"user_id": f"eq.{int(user_id)}"}, prefer="return=minimal")
        self._saved.pop(user_id, None)

    async def refresh_user_data(self, user_id: int, user_data: dict[str, Any]) -> None:
        return None

    async def get_chat_data(self) -> dict[int, dict[str, Any]]:
        return {}

    async def update_chat_data(self, chat_id: int, data: dict[str, Any]) -> None:
        return None

    async def drop_chat_data(self, chat_id: int) -> None:
        return None

    async def refresh_chat_data(self, chat_id: int, chat_data: dict[str, Any]) -> None:
        return None

    async def get_bot_data(self) -> dict[str, Any]:
        return {}

    async def update_bot_data(self, data: dict[str, Any]) -> None:
        return None

    async def refresh_bot_data(self, bot_data: dict[str, Any]) -> None:
        return None

    async def get_callback_data(self) -> None:
        return None

    async def update_callback_data(self, data: Any) -> None:
        return None

    async def get_conversations(self, name: str) -> dict:
        return {}

    async def update_conversation(self, name: str, key: Any, new_state: object | None) -> None:
        return None

    async def flush(self) -> None:
        return None
