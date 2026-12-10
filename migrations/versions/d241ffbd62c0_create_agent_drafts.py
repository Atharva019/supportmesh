"""Add private agent setup drafts."""

import sqlalchemy as sa
from alembic import op

revision = "d241ffbd62c0"
down_revision = "b7e0a33fa416"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_drafts",
        sa.Column("key_digest", sa.String(64), primary_key=True),
        sa.Column("workspace_name", sa.String(80), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("agent_drafts")
