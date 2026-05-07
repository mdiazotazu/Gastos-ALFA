from __future__ import annotations

from gastos_bot.openai_extractor import _detect_explicit_category
from gastos_bot.openai_extractor import _normalize_payload


def test_detect_explicit_category_uses_known_name_directly():
    payload = {"responsable": "Supermercado Dia", "categoria": "general"}

    assert _detect_explicit_category(payload) == "Supermercado"


def test_detect_explicit_category_handles_case_and_accents():
    assert _detect_explicit_category({"note": "Pago de GYM mensual"}) == "Gym"
    assert _detect_explicit_category({"note": "Compra en quimica central"}) == "Química"
    assert _detect_explicit_category({"note": "Factura de servicios"}) == "Servicios"


def test_normalize_payload_prefers_explicit_category_over_inferred_one():
    normalized = _normalize_payload(
        {
            "responsable": "Supermercado Dia",
            "fecha": "2026-05-01",
            "importe": 6300,
            "categoria": "general",
            "confidence": "high",
            "needs_confirmation": False,
        }
    )

    assert normalized["category"] == "Supermercado"


def test_normalize_payload_keeps_existing_category_when_no_direct_match():
    normalized = _normalize_payload(
        {
            "responsable": "Local X",
            "fecha": "2026-05-01",
            "importe": 6300,
            "categoria": "General",
            "confidence": "high",
            "needs_confirmation": False,
        }
    )

    assert normalized["category"] == "General"
