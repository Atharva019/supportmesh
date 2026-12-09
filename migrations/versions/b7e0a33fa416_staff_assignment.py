"""Record staff availability, ticket ownership, and assignment order."""

import sqlalchemy as sa
from alembic import op

revision = "b7e0a33fa416"
down_revision = "76aed00f1b82"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "staff_members",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("available", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_assigned_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "tickets",
        sa.Column("assignee_id", sa.String(64), sa.ForeignKey("staff_members.id"), nullable=True),
    )
    op.create_index("ix_tickets_assignee_id", "tickets", ["assignee_id"])


def downgrade() -> None:
    op.drop_index("ix_tickets_assignee_id", table_name="tickets")
    op.drop_column("tickets", "assignee_id")
    op.drop_table("staff_members")
