"""Tests for database reset and synthetic demo data management."""

from pathlib import Path

from app.schemas import SessionCreate, TaskCreate
from app.services import create_pending_action, confirm_pending_action, create_session, list_tasks
from app.models import ProposalActionType
from scripts.manage_db import get_db_counts, reset_database, seed_demo_data


def test_seed_demo_and_clean_reset(tmp_path: Path) -> None:
    """Verify demo records are flagged is_demo=True and reset clears everything cleanly."""
    db_file = tmp_path / "manage_test.db"

    counts = seed_demo_data(db_file)
    assert counts["demo_tasks"] == 4
    assert counts["real_tasks"] == 0
    assert counts["demo_handovers"] == 1

    # Running seed_demo_data again is idempotent
    counts_again = seed_demo_data(db_file)
    assert counts_again["demo_tasks"] == 4

    # Add a real user task alongside demo records
    ses = create_session(db_file, SessionCreate(mode="outgoing", display_name="Real Staff"))
    prop = create_pending_action(
        db_file,
        session_id=ses.id,
        action_type=ProposalActionType.CREATE_TASKS,
        validated_payload={
            "tasks": [
                TaskCreate(
                    title="Switch port 4 dead",
                    description="No link LED on patch panel port 4.",
                    location="Network Room",
                    asset_identifier="Switch A",
                    is_demo=False,
                ).model_dump(mode="json")
            ]
        },
    )
    confirm_pending_action(db_file, prop.proposal_id)

    mixed_counts = get_db_counts(db_file)
    assert mixed_counts["demo_tasks"] == 4
    assert mixed_counts["real_tasks"] == 1
    assert any(not t.is_demo for t in list_tasks(db_file))

    cleared = reset_database(db_file)
    assert cleared == {
        "real_tasks": 0,
        "demo_tasks": 0,
        "real_handovers": 0,
        "demo_handovers": 0,
        "sessions": 0,
        "pending_actions": 0,
    }
    assert list_tasks(db_file) == []
