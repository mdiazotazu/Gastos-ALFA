from __future__ import annotations

import base64
import io
import json
import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps


class OpenAIExtractionError(RuntimeError):
    pass


def extract_expense_from_image(image_path: Path, api_key: str, model: str) -> dict[str, Any]:
    try:
        from openai import OpenAI
    except Exception as exc:  # pragma: no cover
        raise OpenAIExtractionError("No pude cargar la librería de OpenAI.") from exc

    client = OpenAI(api_key=api_key)
    data_url = _image_to_data_url(image_path)
    prompt = _build_prompt()

    try:
        response = client.chat.completions.create(
            model=model,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Eres un extractor de gastos para tickets argentinos. Responde solo JSON válido. "
                        "Para la fecha, usa solo lo que esté explícitamente visible en la imagen; si no se ve con claridad, devuelve null. "
                        "No completes fechas con supuestos ni con la fecha actual."
                    ),
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                },
            ],
        )
    except Exception as exc:
        raise OpenAIExtractionError(f"OpenAI falló al analizar la imagen: {exc}") from exc

    content = (response.choices[0].message.content or "").strip()
    payload = _parse_json_content(content)
    return _normalize_payload(payload, strict_date=True)


def extract_expense_from_text(text: str, api_key: str, model: str) -> dict[str, Any]:
    try:
        from openai import OpenAI
    except Exception as exc:  # pragma: no cover
        raise OpenAIExtractionError("No pude cargar la librería de OpenAI.") from exc

    client = OpenAI(api_key=api_key)
    prompt = _build_text_prompt(text)

    try:
        response = client.chat.completions.create(
            model=model,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": "Eres un extractor de gastos. Responde solo JSON válido."},
                {"role": "user", "content": prompt},
            ],
        )
    except Exception as exc:
        raise OpenAIExtractionError(f"OpenAI falló al analizar el texto: {exc}") from exc

    content = (response.choices[0].message.content or "").strip()
    payload = _parse_json_content(content)
    return _normalize_payload(payload)


def _build_prompt() -> str:
    return (
        "Analiza el comprobante e identifica SOLO el gasto principal. "
        "Devuelve un JSON con estas claves exactas: responsable, fecha, importe, moneda, categoria, nota, confidence, needs_confirmation. "
        "Reglas: moneda por defecto ARS; si ves '$', asume ARS; el importe debe ser el TOTAL final pagado, no subtotales ni ítems; "
        "la nota debe ir vacía; el responsable debe ser texto libre y si no se ve usa null; fecha en formato YYYY-MM-DD o null; categoria debe ser el texto exacto que corresponda, sin mapearlo a otra categoría; confidence en high, medium o low; "
        "needs_confirmation debe ser true si cualquier dato es dudoso o faltante. "
        "No inventes datos. Si no estás seguro, usa null y confidence low."
    )


def _build_text_prompt(text: str) -> str:
    return (
        "Analiza este mensaje libre y extrae cualquier dato de gasto que encuentres. "
        "Devuelve un JSON con estas claves exactas: responsable, fecha, importe, moneda, categoria, nota, confidence, needs_confirmation. "
        "Reglas: si aparece un importe solo, devuélvelo aunque falten otros campos; moneda por defecto ARS; si ves '$', asume ARS; "
        "responsable debe ser texto libre; fecha en formato YYYY-MM-DD o null; categoria debe ser el texto exacto indicado por el usuario, sin mapear a otra categoría; "
        "confidence en high, medium o low; needs_confirmation true si faltan datos para guardar o si hay dudas. "
        "No inventes datos. Si no puedes detectar un campo, usa null.\n\n"
        f"Mensaje: {text}"
    )


def _image_to_data_url(image_path: Path) -> str:
    with Image.open(image_path) as image:
        image = ImageOps.exif_transpose(image)
        image = image.convert("RGB")
        image.thumbnail((1600, 1600))
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=85, optimize=True)
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def _parse_json_content(content: str) -> dict[str, Any]:
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        start = content.find("{")
        end = content.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(content[start : end + 1])
        raise OpenAIExtractionError("OpenAI no devolvió JSON válido.")


def _normalize_payload(payload: dict[str, Any], strict_date: bool = False) -> dict[str, Any]:
    confidence = str(payload.get("confidence") or "low").strip().lower()
    if confidence not in {"high", "medium", "low"}:
        confidence = "low"

    responsable = str(payload.get("responsable") or payload.get("responsable_name") or "").strip() or None

    category = str(payload.get("categoria") or payload.get("category") or "").strip() or None

    currency = str(payload.get("moneda") or payload.get("currency") or "ARS").strip().upper()
    if currency != "ARS":
        currency = "ARS"

    date_value = payload.get("fecha") or payload.get("date")
    if date_value is not None:
        date_value = str(date_value).strip()
        if not date_value:
            date_value = None
        else:
            date_value = _normalize_date_value(date_value, strict=strict_date)

    amount_value = payload.get("importe") if "importe" in payload else payload.get("amount")
    amount: float | None
    try:
        amount = float(amount_value) if amount_value is not None else None
        if amount is not None and amount <= 0:
            amount = None
    except (TypeError, ValueError):
        amount = None

    needs_confirmation = bool(payload.get("needs_confirmation"))
    if confidence == "low" or not responsable or date_value is None or amount is None or not category:
        needs_confirmation = True

    return {
        "responsable": responsable,
        "date": date_value,
        "amount": amount,
        "currency": currency,
        "category": category,
        "note": "",
        "confidence": confidence,
        "needs_confirmation": needs_confirmation,
        "raw": payload,
    }


def _normalize_date_value(value: str, strict: bool = False) -> str | None:
    if re.match(r"^\d{4}-\d{2}-\d{2}$", value):
        return value

    if strict and not re.search(r"\d{1,4}[/-]\d{1,2}[/-]\d{1,4}", value):
        return None

    try:
        from dateparser import parse
    except Exception:
        return None

    parsed = parse(value, languages=["es", "en"], settings={"DATE_ORDER": "DMY", "PREFER_DATES_FROM": "past"})
    return parsed.date().isoformat() if parsed else None
