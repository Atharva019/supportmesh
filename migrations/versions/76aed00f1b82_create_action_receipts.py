"""Record the settlement of a verified proposal atomically with its writes."""

import sqlalchemy as sa
from alembic import op

revision = "76aed00f1b82"
down_revision = "4f8ef1950682"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "action_receipts",
        sa.Column("ticket_id", sa.String(64), primary_key=True),
        sa.Column(
            "customer_id",
            sa.String(64),
            sa.ForeignKey("customers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("action_digest", sa.String(64), nullable=False),
        sa.Column("executed", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("action_receipts")
