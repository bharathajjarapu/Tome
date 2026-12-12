"""Record pending file deletions and index ordered history."""

import sqlalchemy as sa

from alembic import op

revision = "09a7cb240bb1"
down_revision = "93c7b1a2de48"


def upgrade() -> None:
    """Keep cleanup independent of deleted rows and replace redundant indexes."""
    op.create_table(
        "cleanup",
        sa.Column("document_id", sa.Uuid(), primary_key=True),
        sa.Column("storage_key", sa.String(200), nullable=False),
        sa.Column(
            "retry_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_history", "messages", ["conversation_id", "created_at", "id"])
    op.drop_index("ix_messages_conversation_id", table_name="messages")
    op.drop_index("ix_documents_sha256", table_name="documents")


def downgrade() -> None:
    """Restore the previous indexes after pending deletions finish."""
    if op.get_bind().scalar(sa.text("SELECT 1 FROM cleanup LIMIT 1")):
        raise RuntimeError("Finish pending document cleanup before downgrading")
    op.create_index("ix_documents_sha256", "documents", ["sha256"])
    op.create_index("ix_messages_conversation_id", "messages", ["conversation_id"])
    op.drop_index("ix_history", table_name="messages")
    op.drop_table("cleanup")
