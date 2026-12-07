from __future__ import annotations

import asyncio
import json
from datetime import date

import httpx

from gastos_bot.bot import TELEGRAM_FILE_PREFIX, _media_ref
from gastos_bot.config import Settings
from gastos_bot.models import ExpenseDraft
from gastos_bot.persistence import SupabasePersistence
from gastos_bot.storage import ExpenseStore, build_store
from gastos_bot.supabase_store import SupabaseClient, SupabaseExpenseStore
from gastos_bot.webhook import is_authorized


class FakePostgrest:
    """Imita lo justo de la API REST de Supabase para probar sin red."""

    def __init__(self) -> None:
        self.tables: dict[str, list[dict]] = {"expenses": [], "bot_state": []}
        self.next_id = 1
        self.requests: list[httpx.Request] = []

    def client(self) -> SupabaseClient:
        http_client = httpx.Client(transport=httpx.MockTransport(self.handle))
        return SupabaseClient("https://example.supabase.co", "secret-key", http_client=http_client)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.headers["apikey"] == "secret-key"
        assert request.headers["Authorization"] == "Bearer secret-key"
        path = request.url.path.removeprefix("/rest/v1/")
        params = dict(request.url.params)
        body = json.loads(request.content) if request.content else None

        if path == "rpc/expense_stats":
            rows = self.tables["expenses"]
            return httpx.Response(200, json={"count": len(rows), "amount": sum(row["amount"] for row in rows)})

        table = self.tables[path]
        if request.method == "POST":
            if path == "expenses":
                row = dict(body, id=self.next_id)
                self.next_id += 1
                table.append(row)
                return httpx.Response(201, json=[{"id": row["id"]}])
            table[:] = [row for row in table if row["user_id"] != body["user_id"]]
            table.append(body)
            return httpx.Response(201)

        matched = [row for row in table if self._matches(row, params)]
        if request.method == "GET":
            if params.get("order") == "id.desc":
                matched.sort(key=lambda row: row["id"], reverse=True)
            if params.get("order") == "expense_date.desc":
                matched.sort(key=lambda row: row["expense_date"], reverse=True)
            if "limit" in params:
                matched = matched[: int(params["limit"])]
            return httpx.Response(200, json=matched)
        if request.method == "PATCH":
            for row in matched:
                row.update(body)
            return httpx.Response(200, json=[{"id": row["id"]} for row in matched])
        if request.method == "DELETE":
            table[:] = [row for row in table if row not in matched]
            return httpx.Response(200, json=[{"id": row.get("id")} for row in matched])
        return httpx.Response(405)

    @staticmethod
    def _matches(row: dict, params: dict[str, str]) -> bool:
        for key, value in params.items():
            if key in {"select", "order", "limit"}:
                continue
            if key == "and":
                for condition in value.strip("()").split(","):
                    column, operator, operand = condition.split(".", 2)
                    if operator == "gte" and not row[column] >= operand:
                        return False
                    if operator == "lt" and not row[column] < operand:
                        return False
                continue
            operator, operand = value.split(".", 1)
            if operator == "eq" and str(row[key]) != operand:
                return False
            if operator == "gt" and not row[key] > int(operand):
                return False
        return True


def _draft(amount: float = 1200, category: str = "hogar", day: date = date(2026, 4, 24)) -> ExpenseDraft:
    return ExpenseDraft(
        responsable="Juan",
        expense_date=day,
        amount=amount,
        category=category,
        currency="ARS",
        note="",
        raw_text="raw",
        source_type="text",
    )


def test_supabase_store_persists_updates_lists_and_deletes():
    store = SupabaseExpenseStore(FakePostgrest().client())

    expense_id = store.add_expense(_draft())

    expense = store.get_expense(expense_id)
    assert expense is not None
    assert expense["responsable"] == "Juan"
    assert expense["amount"] == 1200
    assert expense["expense_date"] == "2026-04-24"

    assert store.update_expense_field(expense_id, "amount", 1500)
    assert store.get_expense(expense_id)["amount"] == 1500
    assert not store.update_expense_field(999, "amount", 1)

    assert len(store.list_expenses_for_day(date(2026, 4, 24))) == 1
    assert len(store.list_expenses_for_month(2026, 4)) == 1
    assert store.list_expenses_for_month(2026, 5) == []
    assert store.stats() == {"count": 1, "amount": 1500.0}

    assert store.delete_expense(expense_id)
    assert not store.delete_expense(expense_id)
    assert store.get_expense(expense_id) is None
    assert store.stats() == {"count": 0, "amount": 0.0}


def test_supabase_store_rejects_unknown_field():
    store = SupabaseExpenseStore(FakePostgrest().client())
    try:
        store.update_expense_field(1, "id", 5)
    except ValueError:
        pass
    else:
        raise AssertionError("Expected ValueError")


def test_supabase_store_month_boundaries_and_latest_month():
    store = SupabaseExpenseStore(FakePostgrest().client())
    assert store.get_latest_expense_month() is None
    assert store.get_last_expense() is None

    store.add_expense(_draft(day=date(2026, 11, 30)))
    store.add_expense(_draft(day=date(2026, 12, 1)))
    last_id = store.add_expense(_draft(day=date(2026, 12, 31)))
    store.add_expense(_draft(day=date(2027, 1, 1)))

    assert [row["expense_date"] for row in store.list_expenses_for_month(2026, 12)] == ["2026-12-31", "2026-12-01"]
    assert store.get_latest_expense_month() == (2027, 1)
    assert store.get_last_expense()["id"] == last_id + 1
    assert [row["id"] for row in store.list_expenses(limit=2)] == [last_id + 1, last_id]


def test_supabase_store_delete_all():
    store = SupabaseExpenseStore(FakePostgrest().client())
    store.add_expense(_draft(amount=1000))
    store.add_expense(_draft(amount=500, category="comida"))

    assert store.delete_all_expenses() == 2
    assert store.list_expenses() == []


def test_persistence_saves_and_restores_user_data():
    fake = FakePostgrest()
    pending = {"pending_expense": {"amount": 1000, "missing_fields": ["fecha"]}, "edit_expense_id": 3}

    persistence = SupabasePersistence(fake.client())
    assert asyncio.run(persistence.get_user_data()) == {}
    asyncio.run(persistence.update_user_data(42, pending))

    # Otra instancia simula el siguiente mensaje, que en Vercel arranca de cero.
    restored = asyncio.run(SupabasePersistence(fake.client()).get_user_data())
    assert restored == {42: pending}


def test_persistence_skips_unchanged_data_and_drops_empty_data():
    fake = FakePostgrest()
    persistence = SupabasePersistence(fake.client())
    asyncio.run(persistence.get_user_data())
    asyncio.run(persistence.update_user_data(42, {"edit_expense_id": 3}))

    writes_before = len(fake.requests)
    asyncio.run(persistence.update_user_data(42, {"edit_expense_id": 3}))
    assert len(fake.requests) == writes_before

    asyncio.run(persistence.update_user_data(42, {}))
    assert fake.tables["bot_state"] == []


def test_media_ref_uses_telegram_file_id_without_local_disk(tmp_path):
    local_path = tmp_path / "photo.jpg"

    supabase_store = SupabaseExpenseStore(FakePostgrest().client())
    assert _media_ref(supabase_store, local_path, "abc123") == f"{TELEGRAM_FILE_PREFIX}abc123"

    sqlite_store = ExpenseStore(tmp_path / "expenses.sqlite3")
    assert _media_ref(sqlite_store, local_path, "abc123") == str(local_path)


def _settings(tmp_path, **overrides) -> Settings:
    values = {
        "telegram_bot_token": "token",
        "openai_api_key": None,
        "openai_model": "model",
        "openai_transcription_model": "model",
        "database_path": tmp_path / "expenses.sqlite3",
    }
    values.update(overrides)
    return Settings(**values)


def test_build_store_picks_backend_from_settings(tmp_path):
    assert isinstance(build_store(_settings(tmp_path)), ExpenseStore)
    supabase_settings = _settings(tmp_path, supabase_url="https://example.supabase.co", supabase_key="secret")
    assert isinstance(build_store(supabase_settings), SupabaseExpenseStore)


def test_webhook_requires_matching_secret(tmp_path):
    assert not is_authorized(_settings(tmp_path), None)
    assert not is_authorized(_settings(tmp_path), "anything")

    settings = _settings(tmp_path, webhook_secret="s3cret")
    assert is_authorized(settings, "s3cret")
    assert not is_authorized(settings, "wrong")
    assert not is_authorized(settings, None)
