from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import date

from telegram.error import TimedOut

from gastos_bot.bot import handle_voice
from gastos_bot.bot import handle_text
from gastos_bot.bot import done_command
from gastos_bot.bot import _download_telegram_file
from gastos_bot.bot import _handle_manual_update
from gastos_bot.bot import _handle_delete_all_confirmation
from gastos_bot.bot import _handle_edit_exit_message
from gastos_bot.bot import _handle_pending_message
from gastos_bot.bot import _handle_structured_entry
from gastos_bot.bot import start_command
from gastos_bot.models import ExpenseDraft
from gastos_bot.storage import ExpenseStore


@dataclass
class FakeMessage:
    replies: list[str] = field(default_factory=list)
    voice: object | None = None
    text: str | None = None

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


def test_start_command_includes_expected_format_template():
    update = FakeUpdate()
    context = FakeContext()

    _run(start_command(update, context))

    assert update.message.replies[-1] == (
        "Envíame un gasto en texto, foto o audio, aunque venga incompleto.\n\n"
        "Formato sugerido:\n"
        "👤 Responsable: \n"
        "📅 Fecha: \n"
        "💰 Importe: \n"
        "🏷️ Categoría: \n"
        "📝 Nota:\n\n"
        "También podés escribirlo libremente, por ejemplo: supermercado 6300 hoy.\n"
        "Usa /help para ver comandos.\n"
        "Te voy a pedir solo los datos que falten antes de guardarlo."
    )


def test_pending_expense_partial_update_keeps_pending_without_name_error(tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    update = FakeUpdate()
    context = FakeContext(
        user_data={
            "pending_expense": {
                "responsable": "Juan",
                "date": "2026-04-24",
                "amount": 1000,
                "currency": "ARS",
                "category": None,
                "note": "",
                "source_type": "voice",
                "confidence": "medium",
                "needs_confirmation": True,
                "responsable_detected": True,
                "date_detected": True,
                "amount_detected": True,
                "category_detected": False,
            }
        }
    )

    handled = _run(_handle_pending_message(update, context, store, "categoria general"))

    assert handled is True
    assert context.user_data["pending_expense"]["category"] == "General"
    assert store.stats() == {"count": 0, "amount": 0.0}
    assert "Para guardarlo" in update.message.replies[-1] or "Respondé confirmar" in update.message.replies[-1]


def test_pending_expense_accepts_responsable_label_and_saves(tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    update = FakeUpdate()
    context = FakeContext(
        user_data={
            "pending_expense": {
                "responsable": None,
                "date": "2026-04-24",
                "amount": 1000,
                "currency": "ARS",
                "category": "General",
                "note": "",
                "source_type": "voice",
                "confidence": "high",
                "needs_confirmation": True,
                "responsable_detected": False,
                "date_detected": True,
                "amount_detected": True,
                "category_detected": True,
            }
        }
    )

    handled = _run(_handle_pending_message(update, context, store, "Responsable: Matias"))

    assert handled is True
    assert store.stats() == {"count": 1, "amount": 1000.0}
    assert store.get_expense(1)["responsable"] == "Matias"
    assert "pending_expense" not in context.user_data


def test_pending_expense_accepts_free_text_responsable_and_saves(tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    update = FakeUpdate()
    context = FakeContext(
        user_data={
            "pending_expense": {
                "responsable": None,
                "date": "2026-04-24",
                "amount": 1000,
                "currency": "ARS",
                "category": "General",
                "note": "",
                "source_type": "voice",
                "confidence": "high",
                "needs_confirmation": True,
                "responsable_detected": False,
                "date_detected": True,
                "amount_detected": True,
                "category_detected": True,
            }
        }
    )

    handled = _run(_handle_pending_message(update, context, store, "Juan Pérez"))

    assert handled is True
    assert store.stats() == {"count": 1, "amount": 1000.0}
    assert store.get_expense(1)["responsable"] == "Juan Pérez"
    assert "pending_expense" not in context.user_data


def test_manual_update_edits_active_expense(tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    expense_id = store.add_expense(_draft())
    update = FakeUpdate()
    context = FakeContext(user_data={"active_expense_id": expense_id, "edit_expense_id": expense_id})

    handled = _run(_handle_manual_update(update, context, store, "importe 2500"))

    assert handled is True
    assert store.get_expense(expense_id)["amount"] == 2500
    assert "2500" in update.message.replies[-1]
    assert "ARS" not in update.message.replies[-1]
    assert "Seguís editando este gasto" in update.message.replies[-1]


def test_manual_update_normalizes_category(tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    expense_id = store.add_expense(_draft())
    update = FakeUpdate()
    context = FakeContext(user_data={"active_expense_id": expense_id, "edit_expense_id": expense_id})

    handled = _run(_handle_manual_update(update, context, store, "categoria sUperMercado"))

    assert handled is True
    assert store.get_expense(expense_id)["category"] == "Supermercado"
    assert "Categoría: Supermercado" in update.message.replies[-1]


def test_structured_edit_updates_block_copied_from_bot_and_ignores_empty_note(tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    expense_id = store.add_expense(_draft())
    update = FakeUpdate()
    context = FakeContext(user_data={"active_expense_id": expense_id, "edit_expense_id": expense_id})

    handled = _run(
        _handle_structured_entry(
            update,
            context,
            store,
            "Guardado #29\n\n"
            "👤 Responsable: Matias\n"
            "📅 Fecha: 30/04/2026\n"
            "💰 Importe: 6300\n"
            "🏷️ Categoría: Supermercado\n"
            "📝 Nota:",
        )
    )

    assert handled is True
    expense = store.get_expense(expense_id)
    assert expense["responsable"] == "Matias"
    assert expense["expense_date"] == "2026-04-30"
    assert expense["amount"] == 6300
    assert expense["category"] == "Supermercado"
    assert expense["note"] == ""


def test_structured_edit_accepts_iso_date_and_ignores_no_detectado(tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    expense_id = store.add_expense(_draft())
    update = FakeUpdate()
    context = FakeContext(user_data={"active_expense_id": expense_id, "edit_expense_id": expense_id})

    handled = _run(
        _handle_structured_entry(
            update,
            context,
            store,
            "Responsable: No detectado\n"
            "Fecha: 2026-04-30\n"
            "Importe: 6300\n"
            "Categoría: Supermercado\n"
            "Nota:",
        )
    )

    assert handled is True
    expense = store.get_expense(expense_id)
    assert expense["responsable"] == "Juan"
    assert expense["expense_date"] == "2026-04-30"
    assert expense["amount"] == 6300
    assert expense["category"] == "Supermercado"
    assert expense["note"] == ""


def test_handle_text_uses_openai_fallback_for_edit_mode(monkeypatch, tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    expense_id = store.add_expense(_draft())
    update = FakeUpdate(message=FakeMessage(text="cambia el importe a 6300"))
    context = FakeContext(
        user_data={"active_expense_id": expense_id, "edit_expense_id": expense_id},
        application=FakeApplication(store, FakeSettings()),
    )

    monkeypatch.setattr(
        "gastos_bot.bot.extract_edit_fields_from_text",
        lambda *args, **kwargs: {"responsable": None, "expense_date": None, "amount": 6300, "currency": None, "category": None, "note": None},
    )

    _run(handle_text(update, context))

    assert store.get_expense(expense_id)["amount"] == 6300
    assert update.message.replies[-1].startswith(f"Guardado #{expense_id}")
    assert "Seguís editando este gasto" in update.message.replies[-1]


def test_handle_text_in_edit_mode_asks_which_field_when_message_is_ambiguous(monkeypatch, tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    expense_id = store.add_expense(_draft())
    update = FakeUpdate(message=FakeMessage(text="matias"))
    context = FakeContext(
        user_data={"active_expense_id": expense_id, "edit_expense_id": expense_id},
        application=FakeApplication(store, FakeSettings()),
    )

    monkeypatch.setattr(
        "gastos_bot.bot.extract_edit_fields_from_text",
        lambda *args, **kwargs: {"responsable": None, "expense_date": None, "amount": None, "currency": None, "category": None, "note": None},
    )

    _run(handle_text(update, context))

    assert store.get_expense(expense_id)["responsable"] == "Juan"
    assert update.message.replies[-1] == (
        "No pude entender qué campo querés editar. Probá con este formato:\n\n"
        "👤 Responsable: \n"
        "📅 Fecha: \n"
        "💰 Importe: \n"
        "🏷️ Categoría: \n"
        "📝 Nota:\n\n"
        "Para salir, escribí cancelar o /done."
    )


def test_done_command_exits_edit_mode(tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    update = FakeUpdate()
    context = FakeContext(user_data={"edit_expense_id": 3}, application=FakeApplication(store, FakeSettings()))

    _run(done_command(update, context))

    assert "edit_expense_id" not in context.user_data
    assert update.message.replies[-1] == "Listo. Salí del modo edición."


def test_cancelar_message_exits_edit_mode(tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    update = FakeUpdate()
    context = FakeContext(user_data={"edit_expense_id": 3}, application=FakeApplication(store, FakeSettings()))

    handled = _run(_handle_edit_exit_message(update, context, "cancelar"))

    assert handled is True
    assert "edit_expense_id" not in context.user_data
    assert update.message.replies[-1] == "Listo. Salí del modo edición."


class FakeDownloadedFile:
    async def download_to_drive(self, custom_path: str) -> None:
        with open(custom_path, "wb") as file_handle:
            file_handle.write(b"voice")


class FakeBot:
    async def get_file(self, file_id: str) -> FakeDownloadedFile:
        return FakeDownloadedFile()


class FakeBotWithRetry:
    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.calls = 0

    async def get_file(self, file_id: str) -> FakeDownloadedFile:
        self.calls += 1
        if self.calls <= self.failures:
            raise TimedOut("Timed out")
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
        user_data={"active_expense_id": expense_id, "edit_expense_id": expense_id},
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
        user_data={"active_expense_id": expense_id, "edit_expense_id": expense_id},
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


def test_voice_transcript_does_not_edit_without_edit_mode(monkeypatch, tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    expense_id = store.add_expense(_draft())
    update = FakeUpdate(message=FakeMessage(voice=FakeVoice()))
    context = FakeContext(
        user_data={"active_expense_id": expense_id},
        application=FakeApplication(store, FakeSettings()),
        bot=FakeBot(),
    )

    async def fake_handle_payload(update, context, store, text, source_type, extracted_text=None, media_path=None):
        context.user_data["payload_called"] = text

    monkeypatch.setattr("gastos_bot.bot.transcribe_audio_openai", lambda *args, **kwargs: "nota compra limpieza")
    monkeypatch.setattr("gastos_bot.bot._handle_payload", fake_handle_payload)

    _run(handle_voice(update, context))

    assert store.get_expense(expense_id)["note"] == ""
    assert context.user_data["payload_called"] == "nota compra limpieza"


def test_download_telegram_file_retries_after_timeout(tmp_path):
    bot = FakeBotWithRetry(failures=2)
    context = FakeContext(bot=bot)

    _run(_download_telegram_file(context, "file-id", tmp_path / "audio.ogg"))

    assert bot.calls == 3
    assert (tmp_path / "audio.ogg").exists()


def test_download_telegram_file_raises_after_last_timeout(tmp_path):
    bot = FakeBotWithRetry(failures=3)
    context = FakeContext(bot=bot)

    try:
        _run(_download_telegram_file(context, "file-id", tmp_path / "audio.ogg"))
    except TimedOut:
        pass
    else:
        raise AssertionError("Expected TimedOut")

    assert bot.calls == 3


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
