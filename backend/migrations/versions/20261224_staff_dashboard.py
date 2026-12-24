"""staff dashboard: who has a chat, and how a handoff ended"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c52e8b7f1a34"
down_revision: str | None = "b7a1d2c94e60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("chat_sessions", sa.Column("taken_by", sa.String(length=50), nullable=True))
    op.add_column("chat_sessions", sa.Column("taken_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("staff_alerts", sa.Column("closed_by", sa.String(length=50), nullable=True))
    op.add_column(
        "staff_alerts",
        sa.Column(
            "outcome",
            sa.Enum(
                "returned_to_ai",
                "closed",
                "timeout",
                name="outcome",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("staff_alerts", "outcome")
    op.drop_column("staff_alerts", "closed_by")
    op.drop_column("chat_sessions", "taken_at")
    op.drop_column("chat_sessions", "taken_by")
