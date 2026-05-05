from __future__ import annotations

from datetime import date

from gastos_bot.models import ExpenseDraft
from gastos_bot.storage import ExpenseStore


def _draft(amount: float = 1200, category: str = "hogar") -> ExpenseDraft:
    return ExpenseDraft(
        responsable="Juan",
        expense_date=date(2026, 4, 24),
        amount=amount,
        category=category,
        currency="ARS",
        note="",
        raw_text="raw",
        source_type="text",
    )


def test_storage_persists_updates_lists_and_deletes(tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")

    expense_id = store.add_expense(_draft())

    expense = store.get_expense(expense_id)
    assert expense is not None
    assert expense["responsable"] == "Juan"
    assert expense["amount"] == 1200

    assert store.update_expense_field(expense_id, "amount", 1500)
    assert store.get_expense(expense_id)["amount"] == 1500

    assert len(store.list_expenses_for_day(date(2026, 4, 24))) == 1
    assert len(store.list_expenses_for_month(2026, 4)) == 1
    assert store.stats() == {"count": 1, "amount": 1500.0}

    assert store.delete_expense(expense_id)
    assert store.get_expense(expense_id) is None
    assert store.stats() == {"count": 0, "amount": 0.0}


def test_delete_all_expenses_removes_every_record(tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    store.add_expense(_draft(amount=1000, category="hogar"))
    store.add_expense(_draft(amount=500, category="comida"))

    assert store.stats() == {"count": 2, "amount": 1500.0}
    assert store.delete_all_expenses() == 2
    assert store.list_expenses() == []
    assert store.stats() == {"count": 0, "amount": 0.0}


def test_get_latest_expense_month(tmp_path):
    store = ExpenseStore(tmp_path / "expenses.sqlite3")
    assert store.get_latest_expense_month() is None

    store.add_expense(_draft())
    assert store.get_latest_expense_month() == (2026, 4)
