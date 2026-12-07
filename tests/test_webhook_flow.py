from __future__ import annotations

import asyncio
import json
from datetime import date

from gastos_bot.config import Settings
from gastos_bot.models import ExpenseDraft
from gastos_bot.persistence import SupabasePersistence
from gastos_bot.supabase_store import SupabaseExpenseStore
from gastos_bot.webhook import process_update

from test_supabase_store import FakePostgrest


def _message_update(update_id: int, text: str) -> dict:
    message = {
        "message_id": update_id,
        "date": 1765000000,
        "chat": {"id": 42, "type": "private"},
        "from": {"id": 42, "is_bot": False, "first_name": "Juan"},
        "text": text,
    }
    if text.startswith("/"):
        message["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
    return {"update_id": update_id, "message": message}


def test_conversation_state_survives_between_webhook_calls(monkeypatch, tmp_path):
    """Cada mensaje llega a una instancia nueva, como en Vercel."""
    fake = FakePostgrest()
    sent: list[str] = []

    async def fake_do_request(self, url, method, request_data=None, *args, **kwargs):
        if url.endswith("/getMe"):
            result = {"id": 1, "is_bot": True, "first_name": "Gastos", "username": "gastos_bot"}
        else:
            sent.append(request_data.parameters["text"])
            result = {"message_id": 100, "date": 1765000000, "chat": {"id": 42, "type": "private"}}
        return 200, json.dumps({"ok": True, "result": result}).encode()

    monkeypatch.setattr("telegram.request.HTTPXRequest.do_request", fake_do_request)
    monkeypatch.setattr("gastos_bot.webhook.build_store", lambda settings: SupabaseExpenseStore(fake.client()))
    monkeypatch.setattr(
        "gastos_bot.webhook.build_persistence", lambda settings, store: SupabasePersistence(store.client)
    )

    settings = Settings(
        telegram_bot_token="123:TEST",
        openai_api_key=None,
        openai_model="model",
        openai_transcription_model="model",
        database_path=tmp_path / "unused.sqlite3",
    )
    SupabaseExpenseStore(fake.client()).add_expense(
        ExpenseDraft(
            responsable="Juan",
            expense_date=date(2026, 4, 24),
            amount=1000,
            category="hogar",
            currency="ARS",
            note="",
            raw_text="raw",
            source_type="text",
        )
    )

    asyncio.run(process_update(_message_update(1, "/deleteall"), settings))
    assert "BORRAR TODO" in sent[-1]
    assert fake.tables["bot_state"][0]["data"] == {"pending_delete_all": True}
    assert len(fake.tables["expenses"]) == 1

    asyncio.run(process_update(_message_update(2, "BORRAR TODO"), settings))
    assert sent[-1] == "Eliminé 1 gastos guardados."
    assert fake.tables["expenses"] == []
    assert fake.tables["bot_state"] == []
