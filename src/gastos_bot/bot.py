from __future__ import annotations

import asyncio
import json
import logging
import re
import unicodedata
from dataclasses import asdict
from pathlib import Path
from datetime import date
from datetime import datetime
from typing import Any

from telegram import Update
from telegram import InputFile
from telegram.error import TimedOut
from telegram.ext import Application, ApplicationBuilder, CommandHandler, ContextTypes, MessageHandler, filters

from .category import normalize_category
from .config import Settings, today_local
from .exporting import build_month_xlsx
from .openai_extractor import OpenAIExtractionError, extract_edit_fields_from_text, extract_expense_from_image, extract_expense_from_text
from .models import ExpenseDraft
from .storage import ExpenseStore
from .transcription import transcribe_audio_openai


logger = logging.getLogger(__name__)

TELEGRAM_FILE_PREFIX = "tg:"


def build_application(settings: Settings, store: ExpenseStore, persistence=None) -> Application:
    builder = ApplicationBuilder().token(settings.telegram_bot_token)
    if persistence is not None:
        builder = builder.persistence(persistence)
    application = builder.build()

    application.bot_data["settings"] = settings
    application.bot_data["store"] = store

    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("status", health_command))
    application.add_handler(CommandHandler("health", health_command))
    application.add_handler(CommandHandler("search", search_command))
    application.add_handler(CommandHandler("show", show_command))
    application.add_handler(CommandHandler("last", last_command))
    application.add_handler(CommandHandler("edit", edit_command))
    application.add_handler(CommandHandler("done", done_command))
    application.add_handler(CommandHandler("delete", delete_command))
    application.add_handler(CommandHandler("deleteall", delete_all_command))
    application.add_handler(CommandHandler("clearall", delete_all_command))
    application.add_handler(CommandHandler("today", today_command))
    application.add_handler(CommandHandler("month", month_command))
    application.add_handler(CommandHandler("list", list_command))
    application.add_handler(CommandHandler("stats", stats_command))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    application.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    application.add_handler(MessageHandler(filters.VOICE, handle_voice))

    return application


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "Envíame un gasto en texto, foto o audio, aunque venga incompleto.\n\n"
        "Formato sugerido:\n"
        f"{_format_expected_expense_template(None)}\n\n"
        "También podés escribirlo libremente, por ejemplo: supermercado 6300 hoy.\n"
        "Usa /help para ver comandos.\n"
        "Te voy a pedir solo los datos que falten antes de guardarlo."
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "Comandos:\n"
        "/help - muestra esta ayuda\n"
        "/search #id - devuelve el medio del gasto\n"
        "/show #id - muestra los datos del gasto\n"
        "/last - muestra el último gasto\n"
        "/edit #id - edita un gasto guardado\n"
        "/done - sale del modo edición\n"
        "/delete #id - elimina un gasto guardado\n"
        "/deleteall - elimina todos los gastos guardados\n"
        "/today - resumen de gastos de hoy\n"
        "/month - Resumen del mes actual y generacion de Excel\n"
        "/month MM-AAAA - Resumen del mes indicado y generacion de Excel - Ej: /month 04-2026\n"
        "/month last - Resumen del ultimo mes y generacion de Excel\n"
        "/list - lista los últimos gastos\n"
        "/stats - muestra conteo y total\n\n"
        "También podés enviar texto, foto o audio."
    )


async def health_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.application.bot_data["settings"]
    store: ExpenseStore = context.application.bot_data["store"]
    status = ["OK"]
    status.append(f"DB: {store.describe()}")
    status.append("OpenAI: configurado" if settings.openai_api_key else "OpenAI: no configurado")
    status.append(
        f"Audio: OpenAI ({settings.openai_transcription_model})"
        if settings.openai_api_key
        else "Audio: OpenAI no configurado"
    )
    status.append(f"Texto/Imagen: OpenAI ({settings.openai_model})")
    status.append("Fallbacks: ninguno")
    await update.message.reply_text("\n".join(status))


async def list_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store: ExpenseStore = context.application.bot_data["store"]
    rows = store.list_expenses(limit=10)
    if not rows:
        await update.message.reply_text("No hay gastos guardados todavía.")
        return

    lines = ["Últimos gastos:"]
    for row in rows:
        category = _normalize_category(str(row.get("category") or "general"))
        lines.append(
            f"#{row['id']} {row.get('responsable') or '-'} | {row['expense_date']} | {format_amount(row['amount'])} | {category} | {row['note'] or '-'}"
        )
    await update.message.reply_text("\n".join(lines))


async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store: ExpenseStore = context.application.bot_data["store"]
    stats = store.stats()
    await update.message.reply_text(f"Gastos guardados: {stats['count']}\nTotal importes: {stats['amount']}")


async def search_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store: ExpenseStore = context.application.bot_data["store"]
    expense_id = _extract_id_from_args(context.args)
    if expense_id is None:
        await update.message.reply_text("Usa /search #3")
        return

    expense = store.get_expense(expense_id)
    if not expense or not expense.get("media_path"):
        await update.message.reply_text("No encontré la imagen de ese gasto.")
        return

    context.user_data["active_expense_id"] = expense_id
    source_type = str(expense.get("source_type") or "").lower()
    media_ref = str(expense["media_path"])
    if media_ref.startswith(TELEGRAM_FILE_PREFIX):
        file_id = media_ref[len(TELEGRAM_FILE_PREFIX):]
        if source_type == "voice":
            await update.message.reply_voice(voice=file_id, caption=f"Gasto #{expense_id}")
        else:
            await update.message.reply_photo(photo=file_id, caption=f"Gasto #{expense_id}")
        await update.message.reply_text(format_expense_record(expense))
        return

    media_path = Path(media_ref)
    if not media_path.exists():
        await update.message.reply_text("El archivo guardado no existe en disco.")
        return

    if source_type == "voice":
        with media_path.open("rb") as file_handle:
            await update.message.reply_voice(voice=InputFile(file_handle, filename=media_path.name), caption=f"Gasto #{expense_id}")
    else:
        with media_path.open("rb") as file_handle:
            await update.message.reply_photo(photo=InputFile(file_handle, filename=media_path.name), caption=f"Gasto #{expense_id}")

    await update.message.reply_text(format_expense_record(expense))


async def show_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store: ExpenseStore = context.application.bot_data["store"]
    expense_id = _extract_id_from_args(context.args)
    if expense_id is None:
        await update.message.reply_text("Usa /show #3")
        return

    expense = store.get_expense(expense_id)
    if not expense:
        await update.message.reply_text("No encontré ese gasto.")
        return

    context.user_data["active_expense_id"] = expense_id
    await update.message.reply_text(format_expense_record(expense))


async def last_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store: ExpenseStore = context.application.bot_data["store"]
    expense = store.get_last_expense()
    if not expense:
        await update.message.reply_text("No hay gastos guardados todavía.")
        return

    context.user_data["last_expense_id"] = expense["id"]
    context.user_data["active_expense_id"] = expense["id"]
    await update.message.reply_text(format_expense_record(expense))


async def edit_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store: ExpenseStore = context.application.bot_data["store"]
    expense_id = _resolve_target_expense_id(context)
    if expense_id is None:
        await update.message.reply_text("Usa /edit #3 o primero guarda un gasto.")
        return

    expense = store.get_expense(expense_id)
    if not expense:
        await update.message.reply_text("No encontré ese gasto.")
        return

    context.user_data["edit_expense_id"] = expense_id
    context.user_data["active_expense_id"] = expense_id
    context.user_data["last_expense_id"] = expense_id
    await update.message.reply_text(
        f"Editando #{expense_id}.\n\n{_format_expected_expense_template(expense)}\n\nPara salir, escribí cancelar o /done."
    )


async def done_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.user_data.get("edit_expense_id"):
        await update.message.reply_text("No estás editando ningún gasto ahora.")
        return

    _clear_edit_mode(context)
    await update.message.reply_text("Listo. Salí del modo edición.")


async def delete_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store: ExpenseStore = context.application.bot_data["store"]
    expense_id = _resolve_target_expense_id(context)
    if expense_id is None:
        await update.message.reply_text("Usa /delete #3 o primero guarda un gasto.")
        return

    ok = store.delete_expense(expense_id)
    if not ok:
        await update.message.reply_text("No encontré ese gasto.")
        return

    if context.user_data.get("last_expense_id") == expense_id:
        context.user_data.pop("last_expense_id", None)
    if context.user_data.get("active_expense_id") == expense_id:
        context.user_data.pop("active_expense_id", None)
    if context.user_data.get("edit_expense_id") == expense_id:
        context.user_data.pop("edit_expense_id", None)
    await update.message.reply_text(f"Eliminado #{expense_id}")


async def delete_all_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store: ExpenseStore = context.application.bot_data["store"]
    stats = store.stats()
    if stats["count"] == 0:
        await update.message.reply_text("No hay gastos guardados para eliminar.")
        return

    context.user_data["pending_delete_all"] = True
    await update.message.reply_text(
        "Vas a eliminar todos los gastos guardados.\n"
        f"Cantidad: {stats['count']}\n"
        f"Total: {format_amount(stats['amount'])}\n\n"
        "Para confirmar, escribí exactamente: BORRAR TODO\n"
        "Para cancelar, escribí: cancelar"
    )


async def today_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store: ExpenseStore = context.application.bot_data["store"]
    today = today_local()
    rows = store.list_expenses_for_day(today)
    await update.message.reply_text(format_summary("Gastos de hoy", today.strftime("%d/%m/%Y"), rows))


async def month_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store: ExpenseStore = context.application.bot_data["store"]
    resolved_month = _resolve_month_argument(context.args, store)
    if resolved_month is None:
        await update.message.reply_text("Usa /month, /month MM-AAAA o /month last. Ej: /month 04-2026")
        return

    year, month = resolved_month
    period = f"{month:02d}/{year:04d}"
    rows = store.list_expenses_for_month(year, month)
    await update.message.reply_text(format_summary("Gastos del mes", period, rows))
    if not rows:
        return

    export_path = build_month_xlsx(rows, store.export_dir, year, month)
    with export_path.open("rb") as file_handle:
        await update.message.reply_document(
            document=InputFile(file_handle, filename=export_path.name),
            caption=f"Excel del mes {period}",
        )


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store: ExpenseStore = context.application.bot_data["store"]
    text = update.message.text or ""

    if await _handle_delete_all_confirmation(update, context, store, text):
        return

    if await _handle_pending_message(update, context, store, text):
        return

    if await _handle_edit_exit_message(update, context, text):
        return

    if _looks_like_structured_entry(text):
        if await _handle_structured_entry(update, context, store, text):
            return

    if await _handle_manual_update(update, context, store, text):
        return

    if await _handle_edit_message(update, context, store, text):
        return

    await _handle_payload(update, context, store, text, source_type="text")


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.application.bot_data["settings"]
    store: ExpenseStore = context.application.bot_data["store"]
    photo = update.message.photo[-1]
    media_path = _media_path(store, "photos", f"photo_{photo.file_unique_id}.jpg")

    try:
        await _download_telegram_file(context, photo.file_id, media_path)
    except TimedOut:
        await update.message.reply_text("No pude bajar la foto desde Telegram. Probá de nuevo en unos segundos.")
        return

    if not settings.openai_api_key:
        await update.message.reply_text("OpenAI no está configurado para analizar imágenes.")
        return

    try:
        result = extract_expense_from_image(media_path, api_key=settings.openai_api_key, model=settings.openai_model)
    except OpenAIExtractionError as exc:
        logger.warning("OpenAI extraction failed: %s", exc)
        await update.message.reply_text(f"No pude analizar la foto con OpenAI: {exc}")
        return

    pending = _candidate_from_openai_result(result, _media_ref(store, media_path, photo.file_id), source_type="photo")
    if pending["needs_confirmation"] or pending["missing_fields"]:
        context.user_data["pending_expense"] = pending
        await update.message.reply_text(_format_missing_fields_message(pending))
        return

    draft = _draft_from_pending_payload(pending)
    expense_id = store.add_expense(draft)
    context.user_data["last_expense_id"] = expense_id
    context.user_data["active_expense_id"] = expense_id
    context.user_data.pop("pending_expense", None)
    await update.message.reply_text(format_expense_response(expense_id, draft))


async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.application.bot_data["settings"]
    store: ExpenseStore = context.application.bot_data["store"]
    voice = update.message.voice
    media_path = _media_path(store, "voices", f"voice_{voice.file_unique_id}.ogg")

    try:
        await _download_telegram_file(context, voice.file_id, media_path)
    except TimedOut:
        await update.message.reply_text("No pude bajar el audio desde Telegram. Probá de nuevo en unos segundos.")
        return

    try:
        if not settings.openai_api_key:
            raise RuntimeError("OpenAI no está configurado para transcribir audios.")
        transcript = transcribe_audio_openai(
            media_path,
            api_key=settings.openai_api_key,
            model=settings.openai_transcription_model,
        )
    except Exception as exc:
        logger.warning("Audio transcription failed: %s", exc)
        await update.message.reply_text(f"No pude transcribir el audio con OpenAI: {exc}")
        return

    if await _handle_delete_all_confirmation(update, context, store, transcript):
        return

    if await _handle_pending_message(update, context, store, transcript):
        return

    if await _handle_edit_exit_message(update, context, transcript):
        return

    if _looks_like_structured_entry(transcript):
        if await _handle_structured_entry(update, context, store, transcript):
            return

    if await _handle_manual_update(update, context, store, transcript):
        return

    if await _handle_edit_message(update, context, store, transcript):
        return

    await _handle_payload(
        update,
        context,
        store,
        transcript,
        source_type="voice",
        extracted_text=transcript,
        media_path=_media_ref(store, media_path, voice.file_id),
    )


async def _handle_payload(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    store: ExpenseStore,
    text: str,
    source_type: str,
    extracted_text: str | None = None,
    media_path: str | None = None,
) -> None:
    settings: Settings = context.application.bot_data["settings"]
    if not settings.openai_api_key:
        await update.message.reply_text("OpenAI no está configurado para analizar este mensaje.")
        return

    try:
        result = extract_expense_from_text(text, api_key=settings.openai_api_key, model=settings.openai_model)
    except OpenAIExtractionError as exc:
        logger.warning("OpenAI extraction failed: %s", exc)
        await update.message.reply_text(f"No pude analizar el mensaje con OpenAI: {exc}")
        return

    candidate = _candidate_from_openai_result(result, media_path, source_type=source_type)

    pending = candidate
    detected_count = _count_detected_required_fields(pending)
    if detected_count == 0:
        await update.message.reply_text(_format_no_data_message())
        return

    if pending["missing_fields"]:
        context.user_data["pending_expense"] = pending
        await update.message.reply_text(_format_missing_fields_message(pending))
        return

    draft = _draft_from_pending_payload(pending)
    expense_id = store.add_expense(draft)
    context.user_data["last_expense_id"] = expense_id
    context.user_data["active_expense_id"] = expense_id
    context.user_data.pop("pending_expense", None)
    await update.message.reply_text(
        format_expense_response(expense_id, draft)
    )


def _media_path(store: ExpenseStore, folder: str, filename: str) -> Path:
    media_dir = store.media_dir / folder
    media_dir.mkdir(parents=True, exist_ok=True)
    return media_dir / filename


def _media_ref(store: ExpenseStore, local_path: Path, file_id: str) -> str:
    """Referencia al medio que se guarda con el gasto.

    Con disco permanente se guarda la ruta local. Sin disco (Vercel) se guarda
    el file_id de Telegram, que permite reenviar el archivo sin almacenarlo.
    """
    if getattr(store, "keeps_local_media", True):
        return str(local_path)
    return f"{TELEGRAM_FILE_PREFIX}{file_id}"


async def _download_telegram_file(
    context: ContextTypes.DEFAULT_TYPE,
    file_id: str,
    target_path: Path,
    attempts: int = 3,
) -> None:
    last_error: TimedOut | None = None
    for attempt in range(attempts):
        try:
            file = await context.bot.get_file(file_id)
            await file.download_to_drive(custom_path=str(target_path))
            return
        except TimedOut as exc:
            last_error = exc
            if attempt == attempts - 1:
                break
            await asyncio.sleep(1)
    if last_error is not None:
        raise last_error


async def _handle_manual_update(update: Update, context: ContextTypes.DEFAULT_TYPE, store: ExpenseStore, text: str) -> bool:
    field, value = _parse_edit_command(text)
    if not field:
        return False

    expense_id = _resolve_edit_expense_id(context)
    if not expense_id:
        return False

    return await _apply_edit_fields(update, store, expense_id, {field: value})


async def _handle_edit_message(update: Update, context: ContextTypes.DEFAULT_TYPE, store: ExpenseStore, text: str) -> bool:
    expense_id = _resolve_edit_expense_id(context)
    if not expense_id:
        return False

    stripped = text.strip()
    if not stripped:
        return True

    settings: Settings = context.application.bot_data["settings"]
    if settings.openai_api_key:
        try:
            fields = extract_edit_fields_from_text(stripped, api_key=settings.openai_api_key, model=settings.openai_model)
        except OpenAIExtractionError as exc:
            logger.warning("OpenAI edit extraction failed: %s", exc)
        else:
            if _has_edit_fields(fields):
                return await _apply_edit_fields(update, store, expense_id, fields)

    await update.message.reply_text(
        "No pude entender qué campo querés editar. Probá con este formato:\n\n"
        f"{_format_expected_expense_template(None)}\n\n"
        "Para salir, escribí cancelar o /done."
    )
    return True


async def _handle_pending_message(update: Update, context: ContextTypes.DEFAULT_TYPE, store: ExpenseStore, text: str) -> bool:
    pending = context.user_data.get("pending_expense")
    if not pending:
        return False

    lowered = text.strip().lower()
    if lowered == "confirmar":
        draft = _draft_from_pending_payload(pending)
        expense_id = store.add_expense(draft)
        context.user_data["last_expense_id"] = expense_id
        context.user_data["active_expense_id"] = expense_id
        context.user_data.pop("pending_expense", None)
        await update.message.reply_text(format_expense_response(expense_id, draft))
        return True

    if lowered == "cancelar":
        context.user_data.pop("pending_expense", None)
        await update.message.reply_text("Cancelado. No guardé ese gasto.")
        return True

    if _looks_like_structured_entry(text):
        fields = _parse_structured_fields(text)
        if fields is None:
            await _reply_bad_format(update)
            return True
        _merge_pending_fields(pending, fields)
        return await _save_pending_or_request_confirmation(update, context, store)

    field, value = _parse_edit_command(text)
    if field:
        _merge_pending_fields(pending, {field: value})
        return await _save_pending_or_request_confirmation(update, context, store)

    if _apply_free_text_to_missing_field(pending, text):
        return await _save_pending_or_request_confirmation(update, context, store)

    await update.message.reply_text(
        "Tenés un gasto pendiente. Respondé confirmar/cancelar o corregilo con:\n\n"
        f"{_format_expected_expense_template(pending)}"
    )
    return True


async def _handle_delete_all_confirmation(update: Update, context: ContextTypes.DEFAULT_TYPE, store: ExpenseStore, text: str) -> bool:
    if not context.user_data.get("pending_delete_all"):
        return False

    normalized = text.strip().lower()
    if normalized == "borrar todo":
        deleted_count = store.delete_all_expenses()
        context.user_data.pop("pending_delete_all", None)
        context.user_data.pop("pending_expense", None)
        context.user_data.pop("last_expense_id", None)
        context.user_data.pop("active_expense_id", None)
        context.user_data.pop("edit_expense_id", None)
        await update.message.reply_text(f"Eliminé {deleted_count} gastos guardados.")
        return True

    if normalized == "cancelar":
        context.user_data.pop("pending_delete_all", None)
        await update.message.reply_text("Cancelado. No eliminé los gastos guardados.")
        return True

    await update.message.reply_text(
        "Confirmación inválida. Para eliminar todo escribí exactamente BORRAR TODO, o cancelar."
    )
    return True


async def _save_pending_or_request_confirmation(update: Update, context: ContextTypes.DEFAULT_TYPE, store: ExpenseStore) -> bool:
    pending = context.user_data.get("pending_expense")
    if not pending:
        return True

    normalized = _normalize_pending_payload(pending)
    if normalized is None:
        await _reply_bad_format(update)
        return True

    if normalized["confidence"] != "high" or normalized["needs_confirmation"]:
        context.user_data["pending_expense"] = normalized
        await update.message.reply_text(_format_missing_fields_message(normalized))
        return True

    draft = _draft_from_pending_payload(normalized)
    expense_id = store.add_expense(draft)
    context.user_data["last_expense_id"] = expense_id
    context.user_data["active_expense_id"] = expense_id
    context.user_data.pop("pending_expense", None)
    await update.message.reply_text(format_expense_response(expense_id, draft))
    return True


async def _handle_structured_entry(update: Update, context: ContextTypes.DEFAULT_TYPE, store: ExpenseStore, text: str) -> bool:
    fields = _parse_structured_fields(text)
    if fields is None:
        await update.message.reply_text(
            f"Formato incorrecto. Usá este formato:\n\n{_format_expected_expense_template(None)}"
        )
        return True

    expense_id = _resolve_edit_expense_id(context)
    if not expense_id:
        return False

    if not fields:
        await update.message.reply_text("No encontré campos válidos para actualizar en ese mensaje.")
        return True

    return await _apply_edit_fields(update, store, expense_id, fields)


async def _apply_edit_fields(update: Update, store: ExpenseStore, expense_id: int, fields: dict[str, Any]) -> bool:
    normalized: dict[str, Any] = {}

    if fields.get("expense_date") is not None:
        parsed_date = _parse_date_value(str(fields["expense_date"]))
        if parsed_date is None:
            await update.message.reply_text("No pude leer la fecha. Usá dd/mm/aaaa o aaaa-mm-dd.")
            return True
        normalized["expense_date"] = parsed_date.isoformat()

    if fields.get("amount") is not None:
        amount_value = fields["amount"]
        parsed_amount = amount_value if isinstance(amount_value, (int, float)) else _parse_amount_value(str(amount_value))
        if parsed_amount is None or float(parsed_amount) <= 0:
            await update.message.reply_text("No pude leer el importe.")
            return True
        normalized["amount"] = float(parsed_amount)

    if fields.get("currency") is not None:
        ok, parsed_currency = _validate_currency(str(fields["currency"]))
        if not ok or parsed_currency is None:
            await update.message.reply_text("No pude leer la moneda. Hoy solo acepto ARS.")
            return True
        normalized["currency"] = parsed_currency

    if fields.get("category") is not None:
        normalized["category"] = _normalize_category(str(fields["category"]))

    if fields.get("responsable") is not None:
        normalized["responsable"] = str(fields["responsable"]).strip()

    if fields.get("note") is not None:
        normalized["note"] = str(fields["note"]).strip()

    if not normalized:
        await update.message.reply_text(
            "No pude entender qué campo querés editar. Probá con este formato:\n\n"
            f"{_format_expected_expense_template(None)}\n\n"
            "Para salir, escribí cancelar o /done."
        )
        return True

    for field, value in normalized.items():
        if value is None:
            continue
        store.update_expense_field(expense_id, field, value)

    expense = store.get_expense(expense_id)
    if not expense:
        await update.message.reply_text("No pude recargar el gasto editado.")
        return True

    await update.message.reply_text(f"{format_expense_record(expense)}\n\n{_edit_mode_footer()}")
    return True


def _has_edit_fields(fields: dict[str, Any]) -> bool:
    return any(fields.get(key) is not None for key in ("responsable", "expense_date", "amount", "currency", "category", "note"))


async def _handle_edit_exit_message(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str) -> bool:
    if not context.user_data.get("edit_expense_id"):
        return False

    normalized = text.strip().lower()
    if normalized not in {"cancelar", "/done"}:
        return False

    _clear_edit_mode(context)
    await update.message.reply_text("Listo. Salí del modo edición.")
    return True


def _clear_edit_mode(context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.pop("edit_expense_id", None)


def _edit_mode_footer() -> str:
    return "Seguís editando este gasto. Para salir, escribí cancelar o /done."


def _merge_pending_fields(pending: dict[str, Any], fields: dict[str, str]) -> None:
    for field, value in fields.items():
        if value is None:
            continue
        if field == "responsable":
            pending["responsable"] = value.strip()
            pending["responsable_detected"] = bool(pending["responsable"])
        elif field == "expense_date":
            ok, parsed = _validate_date(value)
            if ok and parsed is not None:
                pending["date"] = parsed.isoformat()
                pending["date_detected"] = True
        elif field == "amount":
            ok, parsed = _validate_amount(value)
            if ok and parsed is not None:
                pending["amount"] = parsed
                pending["amount_detected"] = True
        elif field == "currency":
            ok, parsed = _validate_currency(value)
            if ok and parsed is not None:
                pending["currency"] = parsed
        elif field == "category":
            pending["category"] = _normalize_category(value)
            pending["category_detected"] = bool(pending["category"])
        elif field == "note":
            pending["note"] = value.strip()


def _normalize_pending_payload(pending: dict[str, Any]) -> dict[str, Any] | None:
    result = dict(pending)
    responsable = str(result.get("responsable") or "").strip() or None

    raw_date = result.get("date")
    if raw_date:
        try:
            result["date"] = date.fromisoformat(str(raw_date)).isoformat()
        except ValueError:
            result["date"] = None

    try:
        amount = float(result.get("amount")) if result.get("amount") is not None else None
        if amount is not None and amount <= 0:
            amount = None
    except (TypeError, ValueError):
        amount = None
    result["amount"] = amount

    currency = str(result.get("currency") or "ARS").strip().upper()
    result["currency"] = "ARS" if currency != "ARS" else currency
    category = _normalize_category(str(result.get("category") or "")) or None
    result["category"] = category
    result["responsable"] = responsable
    result["note"] = str(result.get("note") or "").strip()
    result["confidence"] = str(result.get("confidence") or "medium").strip().lower()
    if result["confidence"] not in {"high", "medium", "low"}:
        result["confidence"] = "medium"
    result["responsable_detected"] = bool(result.get("responsable_detected")) or bool(result.get("responsable"))
    result["date_detected"] = bool(result.get("date_detected"))
    result["amount_detected"] = bool(result.get("amount_detected"))
    result["category_detected"] = bool(result.get("category_detected")) or bool(result.get("category"))
    result["missing_fields"] = _missing_required_fields(result)
    result["needs_confirmation"] = result["confidence"] != "high" or bool(result["missing_fields"])
    return result


def _draft_from_pending_payload(pending: dict[str, Any]) -> ExpenseDraft:
    normalized = _normalize_pending_payload(pending)
    if normalized is None:
        raise ValueError("Pending payload invalid")
    missing_fields = _missing_required_fields(normalized)
    if missing_fields:
        raise ValueError("Pending payload incomplete")

    return ExpenseDraft(
        responsable=str(normalized.get("responsable") or "").strip(),
        expense_date=_parse_iso_date(normalized.get("date")) or today_local(),
        amount=float(normalized["amount"]),
        category=_normalize_category(str(normalized.get("category") or "general")),
        currency=str(normalized.get("currency") or "ARS").upper(),
        note=str(normalized.get("note") or "").strip(),
        raw_text=json.dumps(normalized.get("raw", normalized), ensure_ascii=False),
        source_type=str(normalized.get("source_type") or "photo"),
        media_path=normalized.get("media_path"),
        extracted_text=json.dumps(normalized, ensure_ascii=False),
    )


def _candidate_to_pending_payload(candidate) -> dict[str, Any]:
    pending = asdict(candidate)
    pending["date"] = candidate.expense_date.isoformat() if candidate.expense_date else None
    pending["missing_fields"] = _missing_required_fields(pending)
    pending["needs_confirmation"] = bool(candidate.needs_confirmation) or bool(pending["missing_fields"])
    pending["raw"] = pending.get("raw_text", candidate.raw_text)
    return pending


def _candidate_from_openai_result(result: dict[str, Any], media_path: Path | str | None, source_type: str) -> dict[str, Any]:
    pending = {
        "responsable": result.get("responsable"),
        "date": result.get("date"),
        "amount": result.get("amount"),
        "currency": result.get("currency") or "ARS",
        "category": result.get("category"),
        "note": "",
        "raw": result.get("raw", result),
        "source_type": source_type,
        "media_path": str(media_path) if media_path else None,
        "extracted_text": json.dumps(result, ensure_ascii=False),
        "confidence": str(result.get("confidence") or "medium").strip().lower(),
        "needs_confirmation": bool(result.get("needs_confirmation")),
        "responsable_detected": bool(result.get("responsable")),
        "date_detected": bool(result.get("date")),
        "amount_detected": result.get("amount") is not None,
        "category_detected": bool(result.get("category")),
    }
    if pending["confidence"] not in {"high", "medium", "low"}:
        pending["confidence"] = "medium"
    return _normalize_pending_payload(pending)


def _missing_required_fields(payload: dict[str, Any]) -> list[str]:
    missing: list[str] = []
    if not payload.get("responsable_detected"):
        missing.append("responsable")
    if not payload.get("date_detected"):
        missing.append("fecha")
    if not payload.get("amount_detected"):
        missing.append("importe")
    if not payload.get("category_detected"):
        missing.append("categoría")
    return missing


def _count_detected_required_fields(payload: dict[str, Any]) -> int:
    return sum(
        1
        for key in ("responsable_detected", "date_detected", "amount_detected", "category_detected")
        if bool(payload.get(key))
    )


def _apply_free_text_to_missing_field(pending: dict[str, Any], text: str) -> bool:
    missing = pending.get("missing_fields") or _missing_required_fields(pending)
    if len(missing) != 1:
        return False

    field = missing[0]
    value = text.strip()
    if not value:
        return False

    if field == "fecha":
        parsed = _parse_date_value(value)
        if not parsed:
            return False
        pending["date"] = parsed.isoformat()
        pending["date_detected"] = True
    elif field == "importe":
        parsed = _parse_amount_value(value)
        if parsed is None:
            return False
        pending["amount"] = parsed
        pending["amount_detected"] = True
    elif field == "responsable":
        pending["responsable"] = value
        pending["responsable_detected"] = True
    elif field == "categoría":
        pending["category"] = _normalize_category(value)
        pending["category_detected"] = True
    else:
        return False

    pending["missing_fields"] = _missing_required_fields(pending)
    pending["needs_confirmation"] = bool(pending["missing_fields"])
    return True


def _format_missing_fields_message(result: dict[str, Any]) -> str:
    responsable = result.get("responsable")
    amount = result.get("amount")
    category = result.get("category")
    date_text = result.get("date")
    responsable_text = str(responsable or "").strip() or None
    amount_text = format_amount(float(amount)) if amount is not None else None
    pieces: list[str] = []
    if result.get("responsable_detected") and responsable_text:
        pieces.append(f"👤 Responsable: {responsable_text}")
    if result.get("date_detected") and date_text:
        pieces.append(f"📅 Fecha: {date_text}")
    if result.get("amount_detected") and amount_text:
        pieces.append(f"💰 Importe: {amount_text}")
    if result.get("category_detected") and category:
        pieces.append(f"🏷️ Categoría: {category}")

    missing = result.get("missing_fields") or []
    if not missing:
        missing_text = ""
    elif len(missing) == 1:
        missing_text = missing[0]
    else:
        missing_text = ", ".join(missing[:-1]) + f" y {missing[-1]}"

    captured = []
    if responsable_text:
        captured.append("el responsable")
    if date_text:
        captured.append("la fecha")
    if amount_text:
        captured.append("el importe")
    if category:
        captured.append("la categoría")

    if captured:
        if len(captured) == 1:
            intro = f"Pude captar {captured[0]}."
        else:
            intro = "Pude captar " + ", ".join(captured[:-1]) + f" y {captured[-1]}."
    else:
        intro = "Pude captar algunos datos."

    message = [intro, "", _format_expected_expense_template(result)]
    if pieces:
        message.append("")
        message.extend(pieces)
        message.append("")

    if missing:
        message.append(f"Para guardarlo, me faltan {missing_text}.")
    else:
        message.append("Respondé confirmar para guardarlo o corregilo con el formato de arriba.")

    return "\n".join(message)


def _format_no_data_message() -> str:
    return (
        "No pude detectar datos de gasto. Usá este formato:\n\n"
        f"{_format_expected_expense_template(None)}"
    )


def _format_expected_expense_template(data: dict[str, Any] | None) -> str:
    return (
        f"👤 Responsable: {_template_responsable_text(data)}\n"
        f"📅 Fecha: {_template_date_text(data)}\n"
        f"💰 Importe: {_template_amount_text(data)}\n"
        f"🏷️ Categoría: {_template_category_text(data)}\n"
        "📝 Nota:"
    )


def _template_responsable_text(data: dict[str, Any] | None) -> str:
    if not data:
        return ""

    responsable = data.get("responsable")
    if responsable:
        return str(responsable)
    return ""


def _template_date_text(data: dict[str, Any] | None) -> str:
    if not data:
        return ""

    if data.get("date_detected") and data.get("date"):
        return _format_display_date(data.get("date"))
    if data.get("expense_date"):
        return _format_display_date(data.get("expense_date"))
    return ""


def _template_amount_text(data: dict[str, Any] | None) -> str:
    if not data:
        return ""

    amount = data.get("amount")
    if amount is not None:
        return format_amount(float(amount))
    return ""


def _template_category_text(data: dict[str, Any] | None) -> str:
    if not data:
        return ""

    category = data.get("category")
    if category:
        return _normalize_category(str(category))
    return ""


def _format_display_date(value: Any) -> str:
    if not value:
        return "20/04/2026"
    try:
        parsed = date.fromisoformat(str(value))
        return parsed.strftime("%d/%m/%Y")
    except ValueError:
        return str(value)


def _parse_iso_date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def _extract_id_from_args(args: list[str]) -> int | None:
    if not args:
        return None
    raw = args[0].lstrip("#")
    if not raw.isdigit():
        return None
    return int(raw)


def _resolve_month_argument(args: list[str], store: ExpenseStore) -> tuple[int, int] | None:
    if not args:
        today = today_local()
        return today.year, today.month

    raw = args[0].strip().lower()
    if raw == "last":
        return store.get_latest_expense_month()

    match = re.match(r"^(\d{1,2})-(\d{4})$", raw)
    if match:
        month = int(match.group(1))
        year = int(match.group(2))
        return (year, month) if 1 <= month <= 12 else None

    match = re.match(r"^(\d{1,2})/(\d{4})$", raw)
    if match:
        month = int(match.group(1))
        year = int(match.group(2))
        return (year, month) if 1 <= month <= 12 else None

    match = re.match(r"^(\d{4})-(\d{1,2})$", raw)
    if match:
        year = int(match.group(1))
        month = int(match.group(2))
        return (year, month) if 1 <= month <= 12 else None

    return None


def _resolve_target_expense_id(context: ContextTypes.DEFAULT_TYPE) -> int | None:
    expense_id = _extract_id_from_args(context.args)
    if expense_id is not None:
        return expense_id
    return context.user_data.get("active_expense_id") or context.user_data.get("last_expense_id")


def _resolve_edit_expense_id(context: ContextTypes.DEFAULT_TYPE) -> int | None:
    return context.user_data.get("edit_expense_id")


def _parse_edit_command(text: str) -> tuple[str | None, str | None]:
    normalized = text.strip()
    patterns = {
        "responsable": r"^(?:[^\w\s]+\s*)?(?:responsable)\s*[:=-]?\s*(.*)$",
        "expense_date": r"^(?:[^\w\s]+\s*)?(?:fecha)\s*[:=-]?\s*(.*)$",
        "amount": r"^(?:[^\w\s]+\s*)?(?:importe|monto|total)\s*[:=-]?\s*(.*)$",
        "category": r"^(?:[^\w\s]+\s*)?(?:categoria|categoría)\s*[:=-]?\s*(.*)$",
        "currency": r"^(?:[^\w\s]+\s*)?(?:moneda)\s*[:=-]?\s*(.*)$",
        "note": r"^(?:[^\w\s]+\s*)?(?:nota)\s*[:=-]?\s*(.*)$",
    }
    for field, pattern in patterns.items():
        match = re.match(pattern, normalized, flags=re.IGNORECASE)
        if match:
            value = _clean_structured_field_value(field, match.group(1))
            if value is None:
                return None, None
            return field, value
    return None, None


def _looks_like_structured_entry(text: str) -> bool:
    return _parse_structured_fields(text) is not None


def _parse_structured_fields(text: str) -> dict[str, str] | None:
    matches = list(
        re.finditer(
            r"(?i)(?:[^\w\s]+\s*)?(responsable|fecha|importe|monto|categoria|categoría|moneda|nota)\s*[:=-]?\s*",
            text,
        )
    )
    if not matches:
        return None

    result: dict[str, str] = {}
    for index, match in enumerate(matches):
        key = match.group(1).lower()
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        value = _clean_structured_field_value(key, text[start:end])
        if value is None:
            continue
        if key == "responsable":
            key = "responsable"
        elif key in ("importe", "monto"):
            key = "amount"
        elif key in ("categoria", "categoría"):
            key = "category"
        elif key == "fecha":
            key = "expense_date"
        elif key == "moneda":
            key = "currency"
        elif key == "nota":
            key = "note"

        result[key] = value

    return result or None


def _clean_structured_field_value(field: str, value: str) -> str | None:
    cleaned = value.strip(" \t\r\n,|.;")
    if field == "note":
        cleaned = cleaned.rstrip(" \t\r\n")

    if not cleaned:
        return None

    normalized = _normalize_placeholder_value(cleaned)
    if normalized in {"no detectado", "no detectada", "no disponible", "n/a", "na", "-"}:
        return None

    return cleaned


def _normalize_placeholder_value(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return normalized.strip().lower()


def _validate_date(value: str) -> tuple[bool, date | None]:
    if not re.match(r"^\d{1,2}/\d{1,2}/\d{2,4}$", value.strip()):
        return False, None
    try:
        day, month, year = value.strip().split("/")
        year_int = int(year)
        if year_int < 100:
            year_int += 2000
        parsed = date(year_int, int(month), int(day))
        return True, parsed
    except Exception:
        return False, None


def _validate_amount(value: str) -> tuple[bool, float | None]:
    cleaned = _extract_amount_token(value)
    if cleaned is None:
        return False, None
    if cleaned.startswith("-"):
        return False, None
    cleaned = cleaned.replace(".", "").replace(",", ".")
    try:
        parsed = float(cleaned)
        if parsed <= 0:
            return False, None
        return True, parsed
    except ValueError:
        return False, None


def _validate_currency(value: str) -> tuple[bool, str | None]:
    parsed = value.strip().upper()
    if parsed == "ARS":
        return True, parsed
    return False, None


def _normalize_category(value: str) -> str:
    return normalize_category(value)


async def _reply_bad_format(update: Update) -> None:
    await update.message.reply_text(
        f"Formato incorrecto. Usá este formato:\n\n{_format_expected_expense_template(None)}"
    )


def _parse_date_value(value: str) -> date | None:
    compact = value.strip()
    if re.match(r"^\d{4}-\d{1,2}-\d{1,2}$", compact):
        try:
            return date.fromisoformat(compact)
        except ValueError:
            return None

    from dateparser import parse

    parsed = parse(compact, languages=["es", "en"], settings={"DATE_ORDER": "DMY", "PREFER_DATES_FROM": "past"})
    return parsed.date() if parsed else None


def _parse_amount_value(value: str) -> float | None:
    cleaned = _extract_amount_token(value)
    if cleaned is None:
        return None
    cleaned = cleaned.replace(".", "").replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _extract_amount_token(value: str) -> str | None:
    compact = value.strip().replace("ARS", "").replace("$", "").replace(" ", "")
    if not compact:
        return None
    match = re.search(r"-?\d[\d\.,]*", compact)
    return match.group(0) if match else None


def format_amount(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def format_expense_response(expense_id: int, draft) -> str:
    return (
        f"Guardado #{expense_id}\n\n"
        f"👤 Responsable: {draft.responsable or 'No detectado'}\n"
        f"📅 Fecha: {draft.expense_date.strftime('%d/%m/%Y') if draft.expense_date else 'No detectado'}\n"
        f"💰 Importe: {format_amount(draft.amount)}\n"
        f"🏷️ Categoría: {draft.category or 'No detectado'}\n"
        f"📝 Nota: {draft.note or ''}"
    )


def format_expense_record(expense: dict) -> str:
    responsable = expense.get("responsable") or "No detectado"
    expense_date = expense.get("expense_date") or "No detectado"
    if expense_date != "No detectado":
        try:
            expense_date = date.fromisoformat(str(expense_date)).strftime("%d/%m/%Y")
        except ValueError:
            expense_date = str(expense_date)
    amount = format_amount(float(expense.get("amount") or 0)) if expense.get("amount") is not None else "No detectado"
    category = _normalize_category(str(expense.get("category") or "")) or "No detectado"
    note = expense.get("note") or ""
    return (
        f"Guardado #{expense.get('id')}\n\n"
        f"👤 Responsable: {responsable}\n"
        f"📅 Fecha: {expense_date}\n"
        f"💰 Importe: {amount}\n"
        f"🏷️ Categoría: {category}\n"
        f"📝 Nota: {note}"
    )


def format_summary(title: str, period: str, rows: list[dict]) -> str:
    if not rows:
        return f"{title} ({period})\n\nNo hay gastos guardados."

    total = sum(float(row.get("amount") or 0) for row in rows)
    category_totals: dict[str, float] = {}
    for row in rows:
        category = _normalize_category(str(row.get("category") or "general"))
        category_totals[category] = category_totals.get(category, 0) + float(row.get("amount") or 0)

    lines = [
        f"{title} ({period})",
        f"Cantidad: {len(rows)}",
        f"Total: {format_amount(total)}",
        "",
        "Por categoría:",
    ]
    for category, amount in sorted(category_totals.items()):
        lines.append(f"- {category}: {format_amount(amount)}")

    lines.append("")
    lines.append("Detalle:")
    for row in rows:
        category = _normalize_category(str(row.get("category") or "general"))
        lines.append(
            f"#{row['id']} {_format_summary_date(row.get('expense_date'))} | {row.get('responsable') or '-'} | {format_amount(row['amount'])} | {category}"
        )
    return "\n".join(lines)


def _format_summary_date(value: Any) -> str:
    try:
        return date.fromisoformat(str(value)).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return str(value or "-")
