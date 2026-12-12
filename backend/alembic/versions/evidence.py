"""Keep independent document histories, retrieval ranks and answer feedback."""

import sqlalchemy as sa

from alembic import op

revision = "93c7b1a2de48"
down_revision = "8b4f3c729a10"


def upgrade() -> None:
    """Start each existing upload in its own series, even for identical names."""
    op.add_column("documents", sa.Column("series", sa.Uuid()))
    op.add_column(
        "documents", sa.Column("version", sa.Integer(), nullable=False, server_default="1")
    )
    op.execute("UPDATE documents SET series = id")
    # Rebuilding the parent table on SQLite would cascade deletes to jobs and citations.
    if op.get_bind().dialect.name == "postgresql":
        op.alter_column("documents", "series", nullable=False)
    op.create_index("ix_versions", "documents", ["series", "version"], unique=True)
    op.add_column("messages", sa.Column("helpful", sa.Boolean()))
    op.add_column("citations", sa.Column("number", sa.Integer()))
    op.add_column("citations", sa.Column("rank", sa.Integer()))
    op.add_column("citations", sa.Column("score", sa.Float()))


def downgrade() -> None:
    """Keep all files and original citation fields."""
    for column in ("score", "rank", "number"):
        op.drop_column("citations", column)
    op.drop_column("messages", "helpful")
    op.drop_index("ix_versions", table_name="documents")
    op.drop_column("documents", "version")
    op.drop_column("documents", "series")
