from __future__ import annotations

from datetime import date

from gastos_bot.bot import _draft_from_pending_payload
from gastos_bot.bot import _looks_like_structured_entry
from gastos_bot.bot import _normalize_category
from gastos_bot.bot import _parse_structured_fields
from gastos_bot.bot import _resolve_month_argument
from gastos_bot.bot import _validate_amount
from gastos_bot.bot import _validate_currency
from gastos_bot.bot import _validate_date
from gastos_bot.bot import format_summary


def test_parse_structured_entry_fields():
    text = "responsable Juan, fecha 24/04/2026, importe $7.800, categoria hogar, moneda ARS"

    assert _looks_like_structured_entry(text)
    assert _parse_structured_fields(text) == {
        "responsable": "Juan",
        "expense_date": "24/04/2026",
        "amount": "$7.800",
        "category": "hogar",
        "currency": "ARS",
    }


def test_parse_structured_entry_fields_from_voice_style_block():
    text = (
        "Responsable: Matías Díaz de Tasú. "
        "Fecha: 05/05/2026. "
        "Importe: 20.000 pesos y uno. "
        "Categoría: general. "
        "Nota: compra limpieza."
    )

    assert _looks_like_structured_entry(text)
    assert _parse_structured_fields(text) == {
        "responsable": "Matías Díaz de Tasú",
        "expense_date": "05/05/2026",
        "amount": "20.000 pesos y uno",
        "category": "general",
        "note": "compra limpieza",
    }


def test_parse_structured_entry_fields_from_bot_output_block_with_emojis_and_empty_note():
    text = (
        "Guardado #29\n\n"
        "👤 Responsable: Matias\n"
        "📅 Fecha: 30/04/2026\n"
        "💰 Importe: 6300\n"
        "🏷️ Categoría: Supermercado\n"
        "📝 Nota:"
    )

    assert _looks_like_structured_entry(text)
    assert _parse_structured_fields(text) == {
        "responsable": "Matias",
        "expense_date": "30/04/2026",
        "amount": "6300",
        "category": "Supermercado",
    }


def test_parse_structured_entry_ignores_placeholders_without_emojis():
    text = (
        "Responsable: No detectado\n"
        "Fecha: 2026-04-30\n"
        "Importe: 6300\n"
        "Categoría: Supermercado\n"
        "Nota:"
    )

    assert _looks_like_structured_entry(text)
    assert _parse_structured_fields(text) == {
        "expense_date": "2026-04-30",
        "amount": "6300",
        "category": "Supermercado",
    }


def test_validate_date_amount_and_currency():
    assert _validate_date("24/04/2026") == (True, date(2026, 4, 24))
    assert _validate_amount("$7.800,50") == (True, 7800.50)
    assert _validate_currency("ARS") == (True, "ARS")

    assert _validate_date("2026-04-24") == (False, None)
    assert _validate_amount("-10") == (False, None)
    assert _validate_currency("USD") == (False, None)


def test_complete_pending_payload_creates_draft_with_manual_note():
    draft = _draft_from_pending_payload(
        {
            "responsable": "Juan",
            "date": "2026-04-24",
            "amount": 7800,
            "currency": "ARS",
            "category": "sUperMercado",
            "note": "compra limpieza",
            "source_type": "photo",
            "confidence": "high",
            "needs_confirmation": False,
            "responsable_detected": True,
            "date_detected": True,
            "amount_detected": True,
            "category_detected": True,
        }
    )

    assert draft.responsable == "Juan"
    assert draft.expense_date == date(2026, 4, 24)
    assert draft.amount == 7800
    assert draft.currency == "ARS"
    assert draft.category == "Supermercado"
    assert draft.note == "compra limpieza"


def test_normalize_category_title_cases_any_input():
    assert _normalize_category("supermercado") == "Supermercado"
    assert _normalize_category("SUPERMERCADO") == "Supermercado"
    assert _normalize_category("sUperMercado") == "Supermercado"
    assert _normalize_category("Quimica") == "Química"
    assert _normalize_category("Química") == "Química"
    assert _normalize_category("Quìmica") == "Química"
    assert _normalize_category("quimica!!!") == "Química"
    assert _normalize_category("@química.") == "Química"
    assert _normalize_category("comida-rápida") == "Comida rapida"
    assert _normalize_category(" comida RAPIDA ") == "Comida rapida"
    assert _normalize_category("") == ""


def test_format_summary_includes_total_count_and_rows():
    summary = format_summary(
        "Gastos del mes",
        "04/2026",
        [
            {"id": 2, "responsable": "Ana", "expense_date": "2026-04-25", "amount": 500, "currency": "ARS", "category": "comida"},
            {"id": 1, "responsable": "Juan", "expense_date": "2026-04-24", "amount": 1000, "currency": "ARS", "category": "hogar"},
        ],
    )

    assert "Gastos del mes (04/2026)" in summary
    assert "Cantidad: 2" in summary
    assert "Total: 1500" in summary
    assert "ARS" not in summary
    assert "Por categoría:" in summary
    assert "- Comida: 500" in summary
    assert "- Hogar: 1000" in summary
    assert "#2" in summary
    assert "25/04/2026" in summary
    assert "Ana" in summary


def test_format_summary_groups_equivalent_categories_with_accents_and_signs():
    summary = format_summary(
        "Gastos del mes",
        "04/2026",
        [
            {"id": 2, "responsable": "Ana", "expense_date": "2026-04-25", "amount": 500, "currency": "ARS", "category": "Quimica"},
            {"id": 1, "responsable": "Juan", "expense_date": "2026-04-24", "amount": 1000, "currency": "ARS", "category": "Quìmica!!!"},
        ],
    )

    assert "- Química: 1500" in summary
    assert "- Quimica:" not in summary
    assert "- Quìmica" not in summary


class FakeMonthStore:
    def get_latest_expense_month(self):
        return 2026, 4


def test_resolve_month_argument_accepts_supported_formats():
    store = FakeMonthStore()

    assert _resolve_month_argument(["04-2026"], store) == (2026, 4)
    assert _resolve_month_argument(["04/2026"], store) == (2026, 4)
    assert _resolve_month_argument(["2026-04"], store) == (2026, 4)
    assert _resolve_month_argument(["last"], store) == (2026, 4)


def test_resolve_month_argument_rejects_invalid_month():
    store = FakeMonthStore()

    assert _resolve_month_argument(["13-2026"], store) is None
    assert _resolve_month_argument(["13/2026"], store) is None
    assert _resolve_month_argument(["2026-00"], store) is None
    assert _resolve_month_argument(["abril"], store) is None
