from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import date

from gastos_bot.bot import handle_voice
from gastos_bot.bot import _handle_manual_update
from gastos_bot.bot import _handle_delete_all_confirmation
from gastos_bot.bot import _handle_pending_message
from gastos_bot.models import ExpenseDraft
from gastos_bot.storage import ExpenseStore


@dataclass
class FakeMessage:
    replies: list[str] = field(default_factory=list)
    voice: object | None = None

    async def reply_text(self, text: str) -> None:
        self.replies.append(text)


@dataclass
class FakeUpdate:
    message: FakeMessage = field(default_factory=FakeMessage)


@dataclass
class FakeContext:
    user_data: dict = field(default_factory=dict)
    application: object | None = None
    bot: object | None = None


def _run(coro):
    return asyncio.run(coro)


def _draft() -> ExpenseDraft:
    return ExpenseDraft(
        responsable="Juan",
        expense_date=date(2026, 4, 24),
        amount=1000,
        category="hogar",
        currency="ARS",
        note="",
        raw_text="raw",
        source_type="text",
    )


def test_confirmar_saves_pending_expense(tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    update = FakeUpdate()
    context = FakeContext(
        user_data={
            "pending_expense": {
                "responsable": "Juan",
                "date": "2026-04-24",
                "amount": 1000,
                "currency": "ARS",
                "category": "hogar",
                "note": "",
                "source_type": "photo",
                "confidence": "high",
                "needs_confirmation": False,
                "responsable_detected": True,
                "date_detected": True,
                "amount_detected": True,
                "category_detected": True,
            }
        }
    )

    handled = _run(_handle_pending_message(update, context, store, "confirmar"))

    assert handled is True
    assert "pending_expense" not in context.user_data
    assert context.user_data["last_expense_id"] == 1
    assert store.get_expense(1)["amount"] == 1000
    assert update.message.replies[-1].startswith("Guardado #1")


def test_manual_update_edits_active_expense(tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    expense_id = store.add_expense(_draft())
    update = FakeUpdate()
    context = FakeContext(user_data={"active_expense_id": expense_id})

    handled = _run(_handle_manual_update(update, context, store, "importe 2500"))

    assert handled is True
    assert store.get_expense(expense_id)["amount"] == 2500
    assert "2500" in update.message.replies[-1]
    assert "ARS" not in update.message.replies[-1]


def test_manual_update_normalizes_category(tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    expense_id = store.add_expense(_draft())
    update = FakeUpdate()
    context = FakeContext(user_data={"active_expense_id": expense_id})

    handled = _run(_handle_manual_update(update, context, store, "categoria sUperMercado"))

    assert handled is True
    assert store.get_expense(expense_id)["category"] == "Supermercado"
    assert "Categoría: Supermercado" in update.message.replies[-1]


class FakeDownloadedFile:
    async def download_to_drive(self, custom_path: str) -> None:
        with open(custom_path, "wb") as file_handle:
            file_handle.write(b"voice")


class FakeBot:
    async def get_file(self, file_id: str) -> FakeDownloadedFile:
        return FakeDownloadedFile()


class FakeApplication:
    def __init__(self, store: ExpenseStore, settings) -> None:
        self.bot_data = {"store": store, "settings": settings}


class FakeVoice:
    file_id = "voice-file-id"
    file_unique_id = "voice-file-unique-id"


class FakeSettings:
    openai_api_key = "test-key"
    openai_transcription_model = "test-model"
    openai_model = "test-model"


def test_voice_transcript_can_edit_note(monkeypatch, tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    expense_id = store.add_expense(_draft())
    update = FakeUpdate(message=FakeMessage(voice=FakeVoice()))
    context = FakeContext(
        user_data={"active_expense_id": expense_id},
        application=FakeApplication(store, FakeSettings()),
        bot=FakeBot(),
    )
    monkeypatch.setattr("gastos_bot.bot.transcribe_audio_openai", lambda *args, **kwargs: "nota compra limpieza")

    _run(handle_voice(update, context))

    assert store.get_expense(expense_id)["note"] == "compra limpieza"
    assert "Nota: compra limpieza" in update.message.replies[-1]


def test_voice_transcript_with_multiple_labeled_fields_edits_correct_columns(monkeypatch, tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    expense_id = store.add_expense(_draft())
    update = FakeUpdate(message=FakeMessage(voice=FakeVoice()))
    context = FakeContext(
        user_data={"active_expense_id": expense_id},
        application=FakeApplication(store, FakeSettings()),
        bot=FakeBot(),
    )
    monkeypatch.setattr(
        "gastos_bot.bot.transcribe_audio_openai",
        lambda *args, **kwargs: (
            "Responsable: Matías Díaz de Tasú. "
            "Fecha: 05/05/2026. "
            "Importe: 20.000 pesos y uno. "
            "Categoría: general. "
            "Nota: compra limpieza."
        ),
    )

    _run(handle_voice(update, context))

    expense = store.get_expense(expense_id)
    assert expense["responsable"] == "Matías Díaz de Tasú"
    assert expense["expense_date"] == "2026-05-05"
    assert expense["amount"] == 20000
    assert expense["category"] == "General"
    assert expense["note"] == "compra limpieza"


def test_delete_all_confirmation_removes_expenses_and_clears_context(tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    store.add_expense(_draft())
    store.add_expense(_draft())
    update = FakeUpdate()
    context = FakeContext(
        user_data={
            "pending_delete_all": True,
            "last_expense_id": 2,
            "active_expense_id": 2,
            "pending_expense": {"amount": 1000},
        }
    )

    handled = _run(_handle_delete_all_confirmation(update, context, store, "BORRAR TODO"))

    assert handled is True
    assert store.stats() == {"count": 0, "amount": 0.0}
    assert context.user_data == {}
    assert update.message.replies[-1] == "Eliminé 2 gastos guardados."


def test_delete_all_confirmation_can_be_cancelled(tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    store.add_expense(_draft())
    update = FakeUpdate()
    context = FakeContext(user_data={"pending_delete_all": True})

    handled = _run(_handle_delete_all_confirmation(update, context, store, "cancelar"))

    assert handled is True
    assert store.stats() == {"count": 1, "amount": 1000.0}
    assert context.user_data == {}
    assert update.message.replies[-1] == "Cancelado. No eliminé los gastos guardados."
