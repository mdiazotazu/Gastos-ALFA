from __future__ import annotations

import tempfile
from datetime import date
from pathlib import Path
from typing import Any

import httpx

from .models import ExpenseDraft


DETAIL_COLUMNS = "id,responsable,expense_date,amount,category,currency,note,raw_text,source_type,media_path,extracted_text"
LIST_COLUMNS = "id,responsable,expense_date,amount,category,currency,note,source_type"
EDITABLE_FIELDS = {"expense_date", "amount", "category", "currency", "note", "responsable"}


class SupabaseError(RuntimeError):
    pass


class SupabaseClient:
    """Cliente minimo de la API REST de Supabase (PostgREST)."""

    def __init__(self, url: str, key: str, http_client: httpx.Client | None = None) -> None:
        self.base_url = url.rstrip("/") + "/rest/v1"
        self._http = http_client or httpx.Client(timeout=20.0)
        self._headers = {
            "apikey": key,
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        json: Any = None,
        prefer: str | None = None,
    ) -> Any:
        headers = dict(self._headers)
        if prefer:
            headers["Prefer"] = prefer
        try:
            response = self._http.request(method, f"{self.base_url}/{path}", params=params, json=json, headers=headers)
        except httpx.HTTPError as exc:
            raise SupabaseError(f"No pude conectar con Supabase: {exc}") from exc
        if response.status_code >= 400:
            raise SupabaseError(f"Supabase respondio {response.status_code}: {response.text[:300]}")
        if not response.content:
            return None
        return response.json()


class SupabaseExpenseStore:
    """Misma interfaz que ExpenseStore, pero guardando en Supabase."""

    keeps_local_media = False

    def __init__(self, client: SupabaseClient) -> None:
        self.client = client
        self._tmp_dir = Path(tempfile.gettempdir()) / "gastos_bot"

    @property
    def media_dir(self) -> Path:
        return self._tmp_dir / "media"

    @property
    def export_dir(self) -> Path:
        return self._tmp_dir / "exports"

    def describe(self) -> str:
        return "Supabase"

    def add_expense(self, draft: ExpenseDraft) -> int:
        rows = self.client.request(
            "POST",
            "expenses",
            json={
                "responsable": draft.responsable,
                "expense_date": draft.expense_date.isoformat(),
                "amount": draft.amount,
                "category": draft.category,
                "currency": draft.currency,
                "note": draft.note,
                "raw_text": draft.raw_text,
                "source_type": draft.source_type,
                "media_path": draft.media_path,
                "extracted_text": draft.extracted_text,
            },
            params={"select": "id"},
            prefer="return=representation",
        )
        return int(rows[0]["id"])

    def get_expense(self, expense_id: int) -> dict[str, Any] | None:
        rows = self.client.request(
            "GET", "expenses", params={"select": DETAIL_COLUMNS, "id": f"eq.{int(expense_id)}"}
        )
        return rows[0] if rows else None

    def update_expense_field(self, expense_id: int, field: str, value: Any) -> bool:
        if field not in EDITABLE_FIELDS:
            raise ValueError(f"Campo no permitido: {field}")
        rows = self.client.request(
            "PATCH",
            "expenses",
            params={"id": f"eq.{int(expense_id)}", "select": "id"},
            json={field: value},
            prefer="return=representation",
        )
        return bool(rows)

    def list_expenses(self, limit: int = 10) -> list[dict[str, Any]]:
        return self.client.request(
            "GET", "expenses", params={"select": LIST_COLUMNS, "order": "id.desc", "limit": str(int(limit))}
        )

    def get_last_expense(self) -> dict[str, Any] | None:
        rows = self.client.request(
            "GET", "expenses", params={"select": DETAIL_COLUMNS, "order": "id.desc", "limit": "1"}
        )
        return rows[0] if rows else None

    def list_expenses_for_day(self, target_date: date) -> list[dict[str, Any]]:
        return self.client.request(
            "GET",
            "expenses",
            params={"select": LIST_COLUMNS, "expense_date": f"eq.{target_date.isoformat()}", "order": "id.desc"},
        )

    def list_expenses_for_month(self, year: int, month: int) -> list[dict[str, Any]]:
        first_day = date(year, month, 1)
        next_month = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
        return self.client.request(
            "GET",
            "expenses",
            params={
                "select": LIST_COLUMNS,
                "and": f"(expense_date.gte.{first_day.isoformat()},expense_date.lt.{next_month.isoformat()})",
                "order": "id.desc",
            },
        )

    def get_latest_expense_month(self) -> tuple[int, int] | None:
        rows = self.client.request(
            "GET", "expenses", params={"select": "expense_date", "order": "expense_date.desc", "limit": "1"}
        )
        if not rows:
            return None
        latest = date.fromisoformat(str(rows[0]["expense_date"])[:10])
        return latest.year, latest.month

    def delete_expense(self, expense_id: int) -> bool:
        rows = self.client.request(
            "DELETE",
            "expenses",
            params={"id": f"eq.{int(expense_id)}", "select": "id"},
            prefer="return=representation",
        )
        return bool(rows)

    def delete_all_expenses(self) -> int:
        rows = self.client.request(
            "DELETE", "expenses", params={"id": "gt.0", "select": "id"}, prefer="return=representation"
        )
        return len(rows or [])

    def stats(self) -> dict[str, Any]:
        result = self.client.request("POST", "rpc/expense_stats", json={})
        return {"count": int(result["count"]), "amount": float(result["amount"])}
