"""The demo data follows the practice's own rules."""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path


def test_demo_data(tmp_path: Path):
    db = tmp_path / "demo.db"
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db}"}
    subprocess.run([sys.executable, "-m", "app.seed"], cwd=Path(__file__).parents[1], env=env, check=True,
                   capture_output=True)
    con = sqlite3.connect(db)
    # A doctor sees one patient at a time.
    busy = con.execute("SELECT practitioner_id, COUNT(*) FROM appointments WHERE status = 'with_doctor' "
                       "GROUP BY practitioner_id HAVING COUNT(*) > 1").fetchall()
    assert busy == []
    # Joseph Mahlangu can sign in to the patient app with his own number.
    row = con.execute("SELECT mobile_number FROM patients WHERE first_name = 'Joseph'").fetchone()
    assert row == ("+27820000006",)
    # The work queue has something for every role.
    roles = {r for (r,) in con.execute("SELECT DISTINCT assigned_role FROM tasks WHERE status = 'open'")}
    assert roles == {"doctor", "nurse", "receptionist", "billing_admin"}
    # Claims in every status, so each list on the claims page has something in it.
    statuses = {s for (s,) in con.execute("SELECT DISTINCT status FROM claims")}
    assert statuses == {"ready", "needs_correction", "submitted", "pending", "accepted", "rejected",
                        "part_paid", "paid", "closed"}
    assert con.execute("SELECT COUNT(*) FROM scheme_rules").fetchone() == (3,)
    assert con.execute("SELECT COUNT(*) FROM benefit_checks").fetchone()[0] >= 2
    # One conversation each for reception, the nurse, billing and the automatic reply.
    talks = con.execute("SELECT topic, needs_staff FROM conversations ORDER BY topic").fetchall()
    assert talks == [("account", 0), ("booking", 1), ("directions_hours", 0), ("results_or_medical", 1)]
    keys = con.execute(
        "SELECT kind FROM tasks WHERE dedupe_key LIKE 'conversation:%' AND status = 'open'"
    ).fetchall()
    assert sorted(keys) == [("medical_message",), ("patient_message",)]
    # Waiting times for last week and today, always in the order they happen.
    waits = con.execute("SELECT checked_in_at, with_nurse_at, ready_at, with_doctor_at, completed_at "
                        "FROM appointments WHERE status = 'completed'").fetchall()
    assert len(waits) >= 10 and all(list(w) == sorted(w) for w in waits if None not in w)
    assert all(None not in w for w in waits if w[0])
    sent = con.execute("SELECT status, follow_up_on IS NOT NULL FROM referrals").fetchall()
    assert sent == [("issued", 1)] * 2
    assert con.execute("SELECT COUNT(*) FROM appointments WHERE nurse_prep IS NOT NULL").fetchone()[0] >= 2
