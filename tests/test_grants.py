"""Proyek Supabase baru tidak otomatis memberi hak tabel ke service_role (Data API). Migrasi harus memberikannya."""
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parents[1] / "supabase" / "migrations"


def _sql() -> str:
    return "\n".join(p.read_text(encoding="utf-8").lower() for p in sorted(MIGRATIONS.glob("*.sql")))


def test_service_role_granted_on_all_objects():
    sql = _sql()
    for stmt in (
        "grant usage on schema public to service_role",
        "grant select, insert, update, delete on all tables in schema public to service_role",
        "grant usage, select on all sequences in schema public to service_role",
        "grant execute on all functions in schema public to service_role",
    ):
        assert stmt in sql, stmt


def test_future_tables_granted_by_default():
    sql = _sql()
    assert "alter default privileges in schema public grant select, insert, update, delete on tables to service_role" in sql
    assert "alter default privileges in schema public grant usage, select on sequences to service_role" in sql
    assert "alter default privileges in schema public grant execute on functions to service_role" in sql
