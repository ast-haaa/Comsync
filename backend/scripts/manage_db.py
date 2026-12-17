"""Database reset, inspection, and optional synthetic demo seeding utility."""

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import get_settings
from app.database import get_db_connection, init_db
from app.models import ProposalActionType, TaskPriority, TaskStatus
from app.schemas import SessionCreate, TaskCreate
from app.services import (
    confirm_pending_action,
    create_pending_action,
    create_session,
    end_session,
    update_task_record,
)
from app.schemas import TaskUpdate


def reset_database(db_path: Path) -> dict[str, int]:
    """Clear all ShiftRelay records and reset autoincrement counters."""
    init_db(db_path)
    with get_db_connection(db_path) as conn:
        conn.execute("DELETE FROM pending_actions;")
        conn.execute("DELETE FROM sessions;")
        conn.execute("DELETE FROM handovers;")
        conn.execute("DELETE FROM tasks;")
        conn.execute(
            "DELETE FROM sqlite_sequence WHERE name IN ('tasks', 'handovers');"
        )
    return get_db_counts(db_path)


def get_db_counts(db_path: Path) -> dict[str, int]:
    """Return record counts distinguishing real user records from synthetic demo data."""
    init_db(db_path)
    with get_db_connection(db_path) as conn:
        real_tasks = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE is_demo = 0;"
        ).fetchone()[0]
        demo_tasks = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE is_demo = 1;"
        ).fetchone()[0]
        real_handovers = conn.execute(
            "SELECT COUNT(*) FROM handovers WHERE is_demo = 0;"
        ).fetchone()[0]
        demo_handovers = conn.execute(
            "SELECT COUNT(*) FROM handovers WHERE is_demo = 1;"
        ).fetchone()[0]
        sessions = conn.execute("SELECT COUNT(*) FROM sessions;").fetchone()[0]
        pending_actions = conn.execute(
            "SELECT COUNT(*) FROM pending_actions;"
        ).fetchone()[0]

    return {
        "real_tasks": int(real_tasks),
        "demo_tasks": int(demo_tasks),
        "real_handovers": int(real_handovers),
        "demo_handovers": int(demo_handovers),
        "sessions": int(sessions),
        "pending_actions": int(pending_actions),
    }


def seed_demo_data(db_path: Path) -> dict[str, int]:
    """Load optional synthetic college-lab demo records marked with is_demo=True."""
    init_db(db_path)
    with get_db_connection(db_path) as conn:
        existing_demo = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE is_demo = 1;"
        ).fetchone()[0]
        if existing_demo > 0:
            return get_db_counts(db_path)

    ses = create_session(
        db_path,
        SessionCreate(mode="outgoing", display_name="Demo Lab Assistant"),
    )
    due_morning = datetime.now(timezone.utc) + timedelta(hours=18)

    p_tasks = create_pending_action(
        db_path,
        session_id=ses.id,
        action_type=ProposalActionType.CREATE_TASKS,
        validated_payload={
            "tasks": [
                TaskCreate(
                    title="System 12 not booting",
                    description="Power indicator turns on briefly with no display output.",
                    location="Computer Lab 2",
                    asset_identifier="System 12",
                    priority=TaskPriority.HIGH,
                    priority_reason="Practical exam scheduled at 9:00 AM",
                    due_at=due_morning,
                    reported_by="Demo Lab Assistant",
                    is_demo=True,
                ).model_dump(mode="json"),
                TaskCreate(
                    title="System 15 network issue",
                    description="Ethernet port loses DHCP connectivity intermittently.",
                    location="Computer Lab 2",
                    asset_identifier="System 15",
                    priority=TaskPriority.HIGH,
                    priority_reason="Needed before morning practical session",
                    due_at=due_morning,
                    reported_by="Demo Lab Assistant",
                    is_demo=True,
                ).model_dump(mode="json"),
                TaskCreate(
                    title="Projector inspection pending",
                    description="Ceiling projector flickers after 15 minutes of use.",
                    location="Computer Lab 1",
                    asset_identifier="Projector 1",
                    priority=TaskPriority.MEDIUM,
                    priority_reason="Afternoon lecture scheduled",
                    due_at=due_morning + timedelta(hours=5),
                    reported_by="Demo Lab Assistant",
                    is_demo=True,
                ).model_dump(mode="json"),
                TaskCreate(
                    title="Software installation completed",
                    description="Installed Python 3.12 and VS Code across Lab 3 systems.",
                    location="Computer Lab 3",
                    asset_identifier="Lab 3 Workstations",
                    priority=TaskPriority.LOW,
                    priority_reason="Completed verification check",
                    reported_by="Demo Lab Assistant",
                    is_demo=True,
                ).model_dump(mode="json"),
            ]
        },
    )
    decision = confirm_pending_action(db_path, p_tasks.proposal_id)
    created_ids = (decision.result or {}).get("task_ids", [])
    if len(created_ids) >= 4:
        update_task_record(
            db_path,
            int(created_ids[3]),
            TaskUpdate(
                status=TaskStatus.RESOLVED,
                resolution_notes="Verified Python 3.12 on all Lab 3 machines.",
            ),
        )

    p_handover = create_pending_action(
        db_path,
        session_id=ses.id,
        action_type=ProposalActionType.GENERATE_HANDOVER,
        validated_payload={
            "created_by": "Demo Lab Assistant",
            "summary": (
                "Lab 2 Systems 12 and 15 require attention before tomorrow's 9 AM practical. "
                "Lab 1 projector inspection is pending. Lab 3 software installation is complete."
            ),
            "unresolved_questions": [
                "Confirm whether Network Room has spare Cat6 patch cables for Lab 2."
            ],
            "is_demo": True,
        },
    )
    confirm_pending_action(db_path, p_handover.proposal_id)
    end_session(db_path, ses.id)
    return get_db_counts(db_path)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Manage ShiftRelay SQLite database state for development and user testing."
    )
    parser.add_argument(
        "action",
        choices=["reset", "seed-demo", "status"],
        help="reset: wipe all rows for clean user testing; seed-demo: insert optional synthetic lab records; status: print counts",
    )
    args = parser.parse_args()

    settings = get_settings()
    db_path = settings.sqlite_path

    if args.action == "reset":
        counts = reset_database(db_path)
        print(f"Database reset cleanly at {db_path}: {counts}")
    elif args.action == "seed-demo":
        counts = seed_demo_data(db_path)
        print(f"Synthetic demo data ready at {db_path}: {counts}")
    else:
        counts = get_db_counts(db_path)
        print(f"Database status at {db_path}: {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
