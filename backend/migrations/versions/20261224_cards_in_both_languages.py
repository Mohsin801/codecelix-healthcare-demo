"""cards in both languages

Cards saved before this change have their words in one language only. They cannot be translated
here, so both languages get the old words. New cards are saved in both.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "b7a1d2c94e60"
down_revision: str | None = "4e989c48fa4f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORDS = "'{insurance,doctor,branch,time}'::text[]"


def upgrade() -> None:
    op.execute(f"""
        UPDATE messages SET data = jsonb_set(data, '{{card}}', (data->'card') - {WORDS}
            || jsonb_build_object('en', words.old, 'ar', words.old))
        FROM (
            SELECT id, jsonb_build_object(
                'insurance', data->'card'->'insurance', 'doctor', data->'card'->'doctor',
                'branch', data->'card'->'branch', 'time', data->'card'->'time') AS old
            FROM messages WHERE data->'card' ? 'insurance'
        ) AS words
        WHERE messages.id = words.id
    """)


def downgrade() -> None:
    op.execute("""
        UPDATE messages
        SET data = jsonb_set(data, '{card}', (data->'card') - 'en' - 'ar' || (data->'card'->'en'))
        WHERE data->'card' ? 'en'
    """)
