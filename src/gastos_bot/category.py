from __future__ import annotations

import re
import unicodedata


KNOWN_CATEGORY_NAMES = {
    "supermercado": "Supermercado",
    "gym": "Gym",
    "gimnasio": "Gym",
    "quimica": "Química",
    "servicios": "Servicios",
    "servicio": "Servicios",
    "farmacia": "Farmacia",
    "combustible": "Combustible",
    "restaurante": "Restaurante",
    "bar": "Bar",
    "kiosco": "Kiosco",
    "peaje": "Peaje",
    "estacionamiento": "Estacionamiento",
}


def normalize_category(value: str) -> str:
    normalized = category_key(value)
    if not normalized:
        return ""
    if normalized in KNOWN_CATEGORY_NAMES:
        return KNOWN_CATEGORY_NAMES[normalized]
    return normalized[0].upper() + normalized[1:]


def category_key(value: str) -> str:
    without_accents = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    lowered = without_accents.lower()
    only_words = re.sub(r"[^a-z0-9]+", " ", lowered)
    return re.sub(r"\s+", " ", only_words).strip()
