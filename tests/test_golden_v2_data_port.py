"""
Regressions for adopting the regenerated golden_v2 data (dev-data-gaurav) on top of the audited code.

1. PII masking never rewrites system-generated `PATH-` hashes. Held-out CASE-V2-0162 produced
   `PATH-BF7175910856`; the phone pattern masked `7175910856` and the worksheet failed verification.
2. Startup seeding adds fixtures that are missing (new showcase alerts) without rewriting alerts already present.
3. A `customers` table created before the PEP / sanctions columns existed gains them on init.
"""

from __future__ import annotations

from pathlib import Path
import sqlite3

import pytest

from src.guardrails.guardrails import mask_pii


@pytest.mark.parametrize("path_id", ["PATH-BF7175910856", "PATH-123456789012", "PATH-98765432100A"])
def test_mask_pii_keeps_path_hashes_intact(path_id: str) -> None:
    masked, found = mask_pii(f"[refs: {path_id}, KYC-ACC-H0162-RT00]")
    assert path_id in masked
    assert found == []


def test_mask_pii_still_masks_standalone_pii_next_to_path_ids() -> None:
    masked, found = mask_pii("PATH-BF7175910856 sender phone 9876543210 pan ABCDE1234F")
    assert "PATH-BF7175910856" in masked
    assert "9876543210" not in masked and "ABCDE1234F" not in masked
    assert {"phone", "pan"} <= set(found)


def test_digit_run_glued_to_letters_is_not_a_phone() -> None:
    _, found = mask_pii("ref BF7175910856X")
    assert "phone" not in found


def test_missing_showcase_fixtures_are_added_without_rewriting_existing_alerts(
    isolated_operational_db: Path,
) -> None:
    from src.db.database import ensure_dev_alerts_seeded, get_db

    with get_db() as conn:
        conn.execute("UPDATE alerts SET status = 'CLOSED' WHERE alert_id = 'ALT-2026-0412'")
        conn.execute("DELETE FROM alerts WHERE alert_id LIKE 'ALT-SHOW-%'")
    added = ensure_dev_alerts_seeded()
    with get_db() as conn:
        show = {r[0] for r in conn.execute("SELECT alert_id FROM alerts WHERE alert_id LIKE 'ALT-SHOW-%'")}
        status = conn.execute("SELECT status FROM alerts WHERE alert_id = 'ALT-2026-0412'").fetchone()[0]
    assert added == 3
    assert show == {"ALT-SHOW-DIAMOND-01", "ALT-SHOW-PEP-01", "ALT-SHOW-SANC-01"}
    assert status == "CLOSED"
    assert ensure_dev_alerts_seeded() == 0


def test_legacy_customers_table_gains_screening_columns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.db import database

    db_path = tmp_path / "legacy.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE customers (customer_id TEXT PRIMARY KEY, full_name TEXT NOT NULL, "
            "synthetic_pan_hash TEXT UNIQUE NOT NULL, kyc_tier TEXT, occupation TEXT NOT NULL, "
            "declared_annual_income_inr TEXT NOT NULL, risk_rating TEXT, onboarding_date TEXT NOT NULL, kyc_notes TEXT)"
        )
        conn.execute(f"PRAGMA user_version = {database.SCHEMA_VERSION}")
    monkeypatch.setenv("SQLITE_DB_PATH", str(db_path))
    database.reset_db_init()
    database.init_db(force=True)
    with sqlite3.connect(db_path) as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(customers)")}
    assert {"pep_flag", "sanctions_flag"} <= cols
    database.reset_db_init()
