from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal


@dataclass(slots=True)
class ExpenseDraft:
    responsable: str
    expense_date: date
    amount: float
    category: str
    currency: str
    note: str
    raw_text: str
    source_type: str
    media_path: str | None = None
    extracted_text: str | None = None


@dataclass(slots=True)
class ExpenseCandidate:
    responsable: str | None
    expense_date: date | None
    amount: float | None
    category: str | None
    currency: str
    note: str
    raw_text: str
    source_type: str
    media_path: str | None = None
    extracted_text: str | None = None
    confidence: Literal["high", "medium", "low"] | None = None
    needs_confirmation: bool = False
    responsable_detected: bool = False
    date_detected: bool = False
    amount_detected: bool = False
    category_detected: bool = False
