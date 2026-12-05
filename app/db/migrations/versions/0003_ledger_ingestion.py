"""columns and table needed to ingest investment statements

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("message", sa.String(length=500), nullable=True))
    op.add_column(
        "transactions",
        sa.Column(
            "tds",
            sa.Numeric(precision=18, scale=2).with_variant(sa.String(64), "sqlite"),
            server_default="0",
            nullable=False,
        ),
    )
    op.add_column("transactions", sa.Column("account_last4", sa.String(length=4), nullable=True))
    op.add_column("transactions", sa.Column("dedupe_key", sa.String(length=64), nullable=True))
    op.create_index("ix_transactions_dedupe_key", "transactions", ["dedupe_key"])
    op.create_table(
        "instruments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "asset_class",
            sa.Enum(
                "stock",
                "mutual_fund",
                "crypto",
                name="asset_class",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("symbol_or_isin", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("quote_symbol", sa.String(length=32), nullable=True),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_instruments"),
        sa.UniqueConstraint(
            "asset_class", "symbol_or_isin", name="uq_instruments_asset_class_symbol_or_isin"
        ),
    )


def downgrade() -> None:
    op.drop_table("instruments")
    op.drop_index("ix_transactions_dedupe_key", table_name="transactions")
    with op.batch_alter_table("transactions") as batch:
        batch.drop_column("dedupe_key")
        batch.drop_column("account_last4")
        batch.drop_column("tds")
    with op.batch_alter_table("documents") as batch:
        batch.drop_column("message")
