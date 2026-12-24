"""WhatsApp: one chat per number, received message ids, delivery status, branch coordinates"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d81f4c2a6b97"
down_revision: str | None = "c52e8b7f1a34"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "chat_sessions",
        sa.Column("last_patient_message_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "uq_chat_sessions_whatsapp_number",
        "chat_sessions",
        ["external_id"],
        unique=True,
        postgresql_where=sa.text("channel = 'whatsapp'"),
    )
    op.add_column(
        "messages",
        sa.Column(
            "delivery",
            sa.Enum(
                *("pending", "sent", "delivered", "read", "failed"),
                name="delivery",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=True,
        ),
    )
    op.add_column("messages", sa.Column("delivery_error", sa.String(length=50), nullable=True))
    op.create_index(
        "ix_messages_pending",
        "messages",
        ["session_id", "id"],
        postgresql_where=sa.text("delivery = 'pending'"),
    )
    op.add_column("branches", sa.Column("latitude", sa.Float(), nullable=True))
    op.add_column("branches", sa.Column("longitude", sa.Float(), nullable=True))
    op.create_table(
        "whatsapp_inbox",
        sa.Column("message_id", sa.String(length=200), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("finished", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["chat_sessions.id"],
            name=op.f("fk_whatsapp_inbox_session_id_chat_sessions"),
        ),
        sa.PrimaryKeyConstraint("message_id", name=op.f("pk_whatsapp_inbox")),
    )


def downgrade() -> None:
    op.drop_table("whatsapp_inbox")
    op.drop_column("branches", "longitude")
    op.drop_column("branches", "latitude")
    op.drop_index("ix_messages_pending", table_name="messages")
    op.drop_column("messages", "delivery_error")
    op.drop_column("messages", "delivery")
    op.drop_index("uq_chat_sessions_whatsapp_number", table_name="chat_sessions")
    op.drop_column("chat_sessions", "last_patient_message_at")
