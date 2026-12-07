from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from .models import ExpenseDraft


class ExpenseStore:
    keeps_local_media = True

    @property
    def media_dir(self) -> Path:
        return self.database_path.parent / "media"

    @property
    def export_dir(self) -> Path:
        return self.database_path.parent / "exports"

    def describe(self) -> str:
        return str(self.database_path)

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.database_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS expenses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    responsable TEXT NOT NULL DEFAULT '',
                    expense_date TEXT NOT NULL,
                    amount REAL NOT NULL,
                    category TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    note TEXT NOT NULL,
                    raw_text TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    media_path TEXT,
                    extracted_text TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            columns = {row[1] for row in conn.execute("PRAGMA table_info(expenses)").fetchall()}
            if "responsable" not in columns:
                conn.execute("ALTER TABLE expenses ADD COLUMN responsable TEXT NOT NULL DEFAULT ''")
            conn.commit()

    def add_expense(self, draft: ExpenseDraft) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO expenses (
                    responsable, expense_date, amount, category, currency, note,
                    raw_text, source_type, media_path, extracted_text, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    draft.responsable,
                    draft.expense_date.isoformat(),
                    draft.amount,
                    draft.category,
                    draft.currency,
                    draft.note,
                    draft.raw_text,
                    draft.source_type,
                    draft.media_path,
                    draft.extracted_text,
                    datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds"),
                ),
            )
            conn.commit()
            return int(cursor.lastrowid)

    def get_expense(self, expense_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, responsable, expense_date, amount, category, currency, note, raw_text, source_type, media_path, extracted_text
                FROM expenses
                WHERE id = ?
                """,
                (expense_id,),
            ).fetchone()
        return dict(row) if row else None

    def update_expense_field(self, expense_id: int, field: str, value: Any) -> bool:
        allowed_fields = {
            "expense_date",
            "amount",
            "category",
            "currency",
            "note",
            "responsable",
        }
        if field not in allowed_fields:
            raise ValueError(f"Campo no permitido: {field}")

        with self._connect() as conn:
            cursor = conn.execute(
                f"UPDATE expenses SET {field} = ? WHERE id = ?",
                (value, expense_id),
            )
            conn.commit()
            return cursor.rowcount > 0

    def list_expenses(self, limit: int = 10) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, responsable, expense_date, amount, category, currency, note, source_type
                FROM expenses
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_last_expense(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, responsable, expense_date, amount, category, currency, note, raw_text, source_type, media_path, extracted_text
                FROM expenses
                ORDER BY id DESC
                LIMIT 1
                """
            ).fetchone()
        return dict(row) if row else None

    def list_expenses_for_day(self, target_date: date) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, responsable, expense_date, amount, category, currency, note, source_type
                FROM expenses
                WHERE expense_date = ?
                ORDER BY id DESC
                """,
                (target_date.isoformat(),),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_expenses_for_month(self, year: int, month: int) -> list[dict[str, Any]]:
        month_prefix = f"{year:04d}-{month:02d}-"
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, responsable, expense_date, amount, category, currency, note, source_type
                FROM expenses
                WHERE expense_date LIKE ?
                ORDER BY id DESC
                """,
                (f"{month_prefix}%",),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_latest_expense_month(self) -> tuple[int, int] | None:
        with self._connect() as conn:
            value = conn.execute(
                "SELECT MAX(substr(expense_date, 1, 7)) AS value FROM expenses"
            ).fetchone()["value"]
        if not value:
            return None
        year, month = str(value).split("-", maxsplit=1)
        return int(year), int(month)

    def delete_expense(self, expense_id: int) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
            conn.commit()
            return cursor.rowcount > 0

    def delete_all_expenses(self) -> int:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM expenses")
            conn.commit()
            return int(cursor.rowcount)

    def stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) AS value FROM expenses").fetchone()["value"]
            total_amount = conn.execute("SELECT COALESCE(SUM(amount), 0) AS value FROM expenses").fetchone()["value"]
            return {"count": int(total), "amount": float(total_amount)}


def build_store(settings):
    """Supabase si esta configurado; si no, SQLite local."""
    if settings.uses_supabase:
        from .supabase_store import SupabaseClient, SupabaseExpenseStore

        return SupabaseExpenseStore(SupabaseClient(settings.supabase_url, settings.supabase_key))
    return ExpenseStore(settings.database_path)
