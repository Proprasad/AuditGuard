"""
Live PostgreSQL checks for the privilege-separated connection wrapper (audit AG2-05 / AG2-06).

The live tests run only when `AUDITGUARD_TEST_PG_DSN` points at a disposable PostgreSQL 16+ database owned by the
DSN user (they apply `scripts/init_db.sql`). Example:

    docker run -d --rm --name ag-pgtest -e POSTGRES_USER=agowner -e POSTGRES_PASSWORD=pw -e POSTGRES_DB=agtest \
        -p 127.0.0.1:55998:5432 postgres:16.10-alpine
    AUDITGUARD_TEST_PG_DSN=postgresql://agowner:pw@127.0.0.1:55998/agtest python -m pytest tests/test_postgres_live.py
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Iterator

import pytest

from src.db import postgres_backend as pb

DSN = os.environ.get("AUDITGUARD_TEST_PG_DSN", "")
live = pytest.mark.skipif(not DSN, reason="set AUDITGUARD_TEST_PG_DSN to run the live PostgreSQL tests")


def test_missing_restricted_role_fails_closed_outside_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.config import settings

    monkeypatch.setattr(settings, "app_env", "production")
    with pytest.raises(pb.RestrictedRoleMissing):
        pb._require_role("auditguard_ro", set())
    assert pb._require_role("auditguard_ro", {"auditguard_ro"}) is True
    monkeypatch.setattr(settings, "app_env", "development")
    assert pb._require_role("auditguard_ro", set()) is False


@pytest.fixture(scope="module")
def pg_dsn() -> Iterator[str]:
    import psycopg

    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute(Path("scripts/init_db.sql").read_text(encoding="utf-8"))  # type: ignore[arg-type]
    pb._KNOWN_ROLES = None
    yield DSN


@pytest.fixture
def one_conn_pool(pg_dsn: str) -> Iterator[str]:
    pb.open_postgres_pool(pg_dsn, min_size=1, max_size=1)
    try:
        yield pg_dsn
    finally:
        pb.close_postgres_pool()


def _one(conn: Any, sql: str) -> str:
    row = conn.execute(sql).fetchone()
    assert row is not None
    return str(row[0])


@live
def test_read_only_session_is_read_only_from_the_first_statement(one_conn_pool: str) -> None:
    import psycopg

    ro = pb.PostgresCompatConnection(one_conn_pool, read_only=True)
    try:
        assert _one(ro, "SHOW transaction_read_only") == "on"
        assert _one(ro, "SELECT current_user") == "auditguard_ro"
        # Bypass the wrapper's SQL guard: PostgreSQL itself must refuse the write.
        with pytest.raises(psycopg.Error):
            ro._conn.execute("INSERT INTO banks (bank_id, bank_name, ifsc_prefix) VALUES ('X', 'x', 'x')")
    finally:
        ro.close()


@live
def test_pooled_connection_comes_back_clean_after_read_only_use(one_conn_pool: str) -> None:
    ro = pb.PostgresCompatConnection(one_conn_pool, read_only=True)
    ro.close()
    rw = pb.PostgresCompatConnection(one_conn_pool)
    try:
        assert _one(rw, "SHOW transaction_read_only") == "off"
        assert _one(rw, "SELECT current_user") != "auditguard_ro"
    finally:
        rw.close()


@live
def test_connection_whose_reset_fails_is_discarded_not_reused(
    one_conn_pool: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import psycopg

    ro = pb.PostgresCompatConnection(one_conn_pool, read_only=True)
    raw = ro._conn

    def failing_rollback() -> None:
        raise psycopg.OperationalError("simulated reset failure")

    monkeypatch.setattr(raw, "rollback", failing_rollback)
    ro.close()
    assert raw.closed, "a connection in an unknown session state must be closed"
    rw = pb.PostgresCompatConnection(one_conn_pool)
    try:
        assert rw._conn is not raw
        assert _one(rw, "SHOW transaction_read_only") == "off"
        assert _one(rw, "SELECT current_user") != "auditguard_ro"
    finally:
        rw.close()


@live
def test_scoped_writer_runs_as_case_writer_and_cannot_write_elsewhere(one_conn_pool: str) -> None:
    import psycopg

    w = pb.PostgresCompatConnection(one_conn_pool, allowed_write_tables={"audit_logs"})
    try:
        assert _one(w, "SELECT current_user") == "auditguard_case_writer"
        with pytest.raises(psycopg.Error):
            w._conn.execute("INSERT INTO banks (bank_id, bank_name, ifsc_prefix) VALUES ('Y', 'y', 'y')")
    finally:
        w.rollback()
        w.close()
