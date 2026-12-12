"""Link each question to its pending or completed answer."""

import sqlalchemy as sa

from alembic import op

revision = "8b4f3c729a10"
down_revision = "7c1e5a9b2f40"


def upgrade() -> None:
    """Preserve the previous next-message rule for existing conversations."""
    op.create_table(
        "answers",
        sa.Column(
            "question_id", sa.Uuid(), sa.ForeignKey("messages.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "reply_id", sa.Uuid(), sa.ForeignKey("messages.id", ondelete="CASCADE"), unique=True
        ),
        sa.Column(
            "claimed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.execute("""
        INSERT INTO answers (question_id, reply_id, claimed_at)
        SELECT id, reply, created_at FROM (
            SELECT id, role, created_at, lead(id) OVER thread AS reply,
                   lead(role) OVER thread AS next_role
            FROM messages
            WINDOW thread AS (PARTITION BY conversation_id ORDER BY created_at, id)
        ) AS history
        WHERE role = 'user' AND next_role = 'assistant'
    """)


def downgrade() -> None:
    """Keep all original messages."""
    op.drop_table("answers")
