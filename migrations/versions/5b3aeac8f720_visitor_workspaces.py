"""Add visitor accounts, durable quotas and document search."""

from alembic import op

revision = "5b3aeac8f720"
down_revision = "d241ffbd62c0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE visitors (
        id varchar(32) PRIMARY KEY, email varchar(320) NOT NULL UNIQUE,
        password_hash text NOT NULL, imported boolean NOT NULL DEFAULT false,
        draft_id varchar(64) NOT NULL UNIQUE REFERENCES agent_drafts(key_digest))""")
    op.execute("""CREATE TABLE visitor_sessions (
        digest varchar(64) PRIMARY KEY, visitor_id varchar(32) NOT NULL REFERENCES visitors(id),
        expires timestamptz NOT NULL)""")
    op.create_index("ix_visitor_sessions_visitor_id", "visitor_sessions", ["visitor_id"])
    op.create_index("ix_visitor_sessions_expires", "visitor_sessions", ["expires"])
    op.execute("""CREATE TABLE visitor_usage (
        day date NOT NULL, bucket varchar(32) NOT NULL, used integer NOT NULL,
        PRIMARY KEY(day, bucket))""")
    op.execute("""CREATE TABLE policy_documents (
        id varchar(32) PRIMARY KEY, draft_id varchar(64) NOT NULL REFERENCES agent_drafts(key_digest),
        title varchar(120) NOT NULL, body text NOT NULL, passages integer NOT NULL)""")
    op.create_index("ix_policy_documents_draft_id", "policy_documents", ["draft_id"])
    op.execute("""CREATE TABLE policy_passages (
        id serial PRIMARY KEY, document_id varchar(32) NOT NULL REFERENCES policy_documents(id)
        ON DELETE CASCADE, page integer, heading text NOT NULL, body text NOT NULL,
        search tsvector GENERATED ALWAYS AS (
          setweight(to_tsvector('english',heading),'A') ||
          setweight(to_tsvector('english',body),'B')
        ) STORED)""")
    op.create_index("ix_policy_passages_document_id", "policy_passages", ["document_id"])
    op.create_index("ix_policy_search", "policy_passages", ["search"], postgresql_using="gin")


def downgrade() -> None:
    for name in (
        "policy_passages",
        "policy_documents",
        "visitor_usage",
        "visitor_sessions",
        "visitors",
    ):
        op.drop_table(name)
