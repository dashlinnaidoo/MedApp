"""Timed jobs run by themselves, once, whichever server gets there first."""

import threading
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import sessionmaker

from app import jobs
from app.db import Base, make_engine
from app.models import Appointment, JobRun, OutboundMessage, Task

from .conftest import TEST_DB
from .test_clinical_billing import booked_patient, setup_team

NOW = datetime(2026, 5, 4, 10, 0, tzinfo=timezone.utc)
QUARTER = timedelta(minutes=15)


@pytest.fixture()
def own_db(tmp_path, monkeypatch):
    """A database that several connections can use at once, like two servers do."""
    engine = make_engine(TEST_DB or f"sqlite:///{tmp_path / 'jobs.db'}")
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    maker = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(jobs, "SessionLocal", maker)
    yield maker
    engine.dispose()


def only(monkeypatch, **fns):
    monkeypatch.setattr(jobs, "JOBS", {name: jobs.Job(fn, QUARTER) for name, fn in fns.items()})


def test_two_servers_run_a_job_once(own_db, monkeypatch):
    ran, start = [], threading.Barrier(4)
    only(monkeypatch, count=lambda db, now: ran.append(now) or 3)

    def server():
        start.wait()
        jobs.run_due(NOW)

    threads = [threading.Thread(target=server) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert ran == [NOW]


def test_a_job_that_is_not_due_waits(own_db, monkeypatch):
    ran = []
    only(monkeypatch, count=lambda db, now: ran.append(now) or 1)
    assert jobs.run_due(NOW) == {"count": 1}
    assert jobs.run_due(NOW + timedelta(minutes=14)) == {}
    assert jobs.run_due(NOW + QUARTER) == {"count": 1}
    assert len(ran) == 2


def test_a_job_that_fails_does_not_stop_the_others(own_db, monkeypatch):
    broken = [True]

    def bad(db, now):
        db.add(JobRun(name="half done"))
        db.flush()
        if broken[0]:
            raise RuntimeError("no network")
        return 1

    only(monkeypatch, bad=bad, good=lambda db, now: 2)
    assert jobs.run_due(NOW) == {"good": 2}
    with own_db() as db:
        assert db.get(JobRun, "bad").last_error == "RuntimeError: no network"
        assert db.get(JobRun, "half done") is None
        assert db.get(JobRun, "good").last_error is None
    # It is tried again soon, not only when its next turn comes.
    broken[0] = False
    assert jobs.run_due(NOW + timedelta(minutes=1)) == {}
    assert jobs.run_due(NOW + jobs.RETRY_AFTER) == {"bad": 1}
    with own_db() as db:
        run = db.get(JobRun, "bad")
        assert run.last_error is None and run.last_finished_at >= run.last_started_at


def test_a_job_still_running_is_not_started_again(own_db, monkeypatch):
    only(monkeypatch, slow=lambda db, now: jobs.run_due(now + timedelta(minutes=20)).get("slow", 0))
    assert jobs.run_due(NOW) == {"slow": 0}
    # A server that was switched off halfway doesn't block the job for ever.
    with own_db() as db:
        db.get(JobRun, "slow").last_finished_at = None
        db.commit()
    assert jobs.run_due(NOW + timedelta(minutes=30)) == {}
    assert jobs.run_due(NOW + jobs.STUCK_AFTER + timedelta(minutes=1)) == {"slow": 0}


def test_the_real_jobs(client, db_session, practice, monkeypatch):
    h = setup_team(client, db_session, practice)
    booked_patient(client, h)
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(
        jobs,
        "SessionLocal",
        sessionmaker(bind=db_session.get_bind(), expire_on_commit=False, autoflush=False),
    )
    db_session.add(
        Task(
            practice_id=practice.id,
            kind="general",
            title="Late",
            assigned_role="receptionist",
            due_at=now - timedelta(hours=1),
        )
    )
    db_session.commit()
    assert set(jobs.JOBS) == {"reminders", "escalate_overdue", "sweep_tasks", "claims_follow_up", "readiness",
                              "waitlist", "delays", "tidy_attempts", "followups"}
    done = jobs.run_due(now)
    assert done["reminders"] == 1 and done["escalate_overdue"] == 1 and "sweep_tasks" in done
    assert jobs.run_due(now) == {}


def test_two_reminder_runs_at_once_send_one_message(own_db, monkeypatch):
    from app.models import BookingSource, Patient, Practice

    with own_db() as db:
        pr = Practice(name="P")
        db.add(pr)
        db.flush()
        p = Patient(
            practice_id=pr.id,
            first_name="A",
            last_name="B",
            date_of_birth=NOW.date(),
            mobile_number="+27820000001",
        )
        db.add(p)
        db.flush()
        db.add(
            Appointment(
                practice_id=pr.id,
                patient_id=p.id,
                starts_at=NOW + timedelta(hours=5),
                source=BookingSource.reception,
                reference="ABC123",
            )
        )
        db.commit()
    with own_db() as one, own_db() as two:
        # The second run read the booking before the first one marked it.
        stale = two.query(Appointment).one()
        assert jobs.send_reminders(one, NOW) == 1
        two.commit()
        assert stale.reminder_sent_at is None
        assert jobs.send_reminders(two, NOW) == 0
        assert one.query(OutboundMessage).count() == 1


def test_the_command_line(own_db, monkeypatch, capsys):
    only(monkeypatch, reminders=lambda db, now: 4, other=lambda db, now: 1)
    jobs.main(["jobs", "reminders"])
    assert "reminders: 4" in capsys.readouterr().out
    jobs.main(["jobs", "reminders"])  # asked for by a person, so it runs even if it just ran
    assert "reminders: 4" in capsys.readouterr().out
    jobs.main(["jobs", "all"])
    out = capsys.readouterr().out
    assert "reminders: 4" in out and "other: 1" in out


def test_the_thread_starts_and_stops(own_db, monkeypatch):
    ran = threading.Event()
    only(monkeypatch, tick=lambda db, now: ran.set() or 1)
    stop = jobs.start_thread()
    assert ran.wait(5)
    stop()


def test_the_sweep_with_no_practices(own_db):
    with own_db() as db:
        assert jobs.JOBS["sweep_tasks"].fn(db, NOW) == 0


def test_two_servers_open_the_same_task_once(own_db):
    from app.models import Practice
    from app.tasks import close_tasks, open_task

    with own_db() as db:
        practice = Practice(name="P")
        db.add(practice)
        db.commit()
        pid = practice.id
    start, ids, closed = threading.Barrier(4), [], []

    def server():
        with own_db() as db:
            start.wait()
            ids.append(open_task(db, pid, "general", "Call", role="receptionist", dedupe_key="k").id)
            db.commit()
            start.wait()
            closed.append(close_tasks(db, pid, "k", outcome="Called"))
            db.commit()

    threads = [threading.Thread(target=server) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert len(ids) == 4 and len(set(ids)) == 1
    assert sorted(closed) == [0, 0, 0, 1]
