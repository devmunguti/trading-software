"""Adopt databases created before Alembic and add their missing web schema."""

from alembic import op
import sqlalchemy as sa

revision = "0002_legacy_schema"
down_revision = "048091960df1"
branch_labels = None
depends_on = None


def _tables(bind) -> set[str]:
    return set(sa.inspect(bind).get_table_names())


def _indexes(bind, table: str) -> set[str]:
    return {item["name"] for item in sa.inspect(bind).get_indexes(table)}


def upgrade() -> None:
    bind = op.get_bind()
    tables = _tables(bind)

    if "web_users" not in tables:
        op.create_table(
            "web_users",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("email", sa.String(254), nullable=False),
            sa.Column("password_hash", sa.String(200), nullable=False),
            sa.Column("role", sa.String(16), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
    if "ix_web_users_email" not in _indexes(bind, "web_users"):
        op.create_index("ix_web_users_email", "web_users", ["email"], unique=True)

    if "web_sessions" not in tables:
        op.create_table(
            "web_sessions",
            sa.Column("token_hash", sa.String(64), nullable=False),
            sa.Column("csrf_hash", sa.String(64), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["web_users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("token_hash"),
        )
    session_indexes = _indexes(bind, "web_sessions")
    if "ix_web_sessions_user_id" not in session_indexes:
        op.create_index("ix_web_sessions_user_id", "web_sessions", ["user_id"], unique=False)
    if "ix_web_sessions_expires_at" not in session_indexes:
        op.create_index("ix_web_sessions_expires_at", "web_sessions", ["expires_at"], unique=False)

    if "web_login_attempts" not in tables:
        op.create_table(
            "web_login_attempts",
            sa.Column("key", sa.String(64), nullable=False),
            sa.Column("failed_attempts", sa.Integer(), nullable=False),
            sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("blocked_until", sa.DateTime(timezone=True), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("key"),
        )

    if "deal_assignments" not in tables:
        op.create_table(
            "deal_assignments",
            sa.Column("trade_key", sa.String(300), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("assigned_by", sa.Integer(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["assigned_by"], ["web_users.id"]),
            sa.ForeignKeyConstraint(["user_id"], ["web_users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("trade_key"),
        )
    if "ix_deal_assignments_user_id" not in _indexes(bind, "deal_assignments"):
        op.create_index("ix_deal_assignments_user_id", "deal_assignments", ["user_id"], unique=False)

    if "journal_entries" not in tables:
        op.create_table(
            "journal_entries",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("owner_id", sa.Integer(), nullable=False),
            sa.Column("symbol", sa.String(32), nullable=False),
            sa.Column("side", sa.String(4), nullable=False),
            sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("entry_price", sa.Float(), nullable=False),
            sa.Column("stop_loss", sa.Float(), nullable=True),
            sa.Column("take_profit", sa.Float(), nullable=True),
            sa.Column("exit_price", sa.Float(), nullable=True),
            sa.Column("profit", sa.Float(), nullable=True),
            sa.Column("notes", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["owner_id"], ["web_users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
    if "ix_journal_entries_owner_id" not in _indexes(bind, "journal_entries"):
        op.create_index("ix_journal_entries_owner_id", "journal_entries", ["owner_id"], unique=False)

    additions = {
        "setups": ("sl_stage", sa.Integer(), "0"),
        "deals": ("position_id", sa.BigInteger(), "0"),
        "symbol_meta": ("last_live_received_at", sa.DateTime(timezone=True), None),
    }
    for table, (column, column_type, default) in additions.items():
        existing = {item["name"] for item in sa.inspect(bind).get_columns(table)}
        if column not in existing:
            server_default = sa.text(default) if default is not None else None
            op.add_column(
                table,
                sa.Column(column, column_type, nullable=default is None, server_default=server_default),
            )


def downgrade() -> None:
    raise RuntimeError("The legacy-schema adoption migration is intentionally irreversible.")
