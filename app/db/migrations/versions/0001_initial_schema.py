"""initial schema

Revision ID: 0001
Revises:
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "documents",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("file_hash", sa.String(length=64), nullable=False),
        sa.Column("doc_type", sa.String(length=32), nullable=True),
        sa.Column("fy", sa.String(length=7), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "uploaded",
                "processing",
                "needs_review",
                "processed",
                "failed",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column(
            "uploaded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_documents")),
        sa.UniqueConstraint("file_hash", name=op.f("uq_documents_file_hash")),
    )
    op.create_table(
        "holdings",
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
        sa.Column(
            "units",
            sa.Numeric(precision=38, scale=18).with_variant(sa.String(64), "sqlite"),
            nullable=False,
        ),
        sa.Column(
            "avg_cost",
            sa.Numeric(precision=38, scale=18).with_variant(sa.String(64), "sqlite"),
            nullable=False,
        ),
        sa.Column(
            "current_price",
            sa.Numeric(precision=38, scale=18).with_variant(sa.String(64), "sqlite"),
            nullable=True,
        ),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_holdings")),
        sa.UniqueConstraint(
            "asset_class",
            "symbol_or_isin",
            "as_of",
            name=op.f("uq_holdings_asset_class_symbol_or_isin_as_of"),
        ),
    )
    op.create_table(
        "prices",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("symbol_or_isin", sa.String(length=64), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column(
            "price",
            sa.Numeric(precision=38, scale=18).with_variant(sa.String(64), "sqlite"),
            nullable=False,
        ),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_prices")),
        sa.UniqueConstraint(
            "symbol_or_isin", "date", "source", name=op.f("uq_prices_symbol_or_isin_date_source")
        ),
    )
    op.create_table(
        "deductions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("fy", sa.String(length=7), nullable=False),
        sa.Column("section", sa.String(length=32), nullable=False),
        sa.Column(
            "amount",
            sa.Numeric(precision=18, scale=2).with_variant(sa.String(64), "sqlite"),
            nullable=False,
        ),
        sa.Column("source_doc_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["source_doc_id"], ["documents.id"], name=op.f("fk_deductions_source_doc_id_documents")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_deductions")),
    )
    op.create_index(op.f("ix_deductions_fy"), "deductions", ["fy"], unique=False)
    op.create_index(
        op.f("ix_deductions_source_doc_id"), "deductions", ["source_doc_id"], unique=False
    )
    op.create_table(
        "income_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("doc_id", sa.Integer(), nullable=False),
        sa.Column("fy", sa.String(length=7), nullable=False),
        sa.Column(
            "head",
            sa.Enum(
                "salary",
                "other_sources",
                "capital_gains",
                name="head",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("sub_type", sa.String(length=64), nullable=True),
        sa.Column(
            "amount",
            sa.Numeric(precision=18, scale=2).with_variant(sa.String(64), "sqlite"),
            nullable=False,
        ),
        sa.Column(
            "tds",
            sa.Numeric(precision=18, scale=2).with_variant(sa.String(64), "sqlite"),
            nullable=False,
        ),
        sa.Column("date", sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(
            ["doc_id"], ["documents.id"], name=op.f("fk_income_events_doc_id_documents")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_income_events")),
    )
    op.create_index(op.f("ix_income_events_doc_id"), "income_events", ["doc_id"], unique=False)
    op.create_index(op.f("ix_income_events_fy"), "income_events", ["fy"], unique=False)
    op.create_table(
        "reconciliation_issues",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("doc_id", sa.Integer(), nullable=True),
        sa.Column("fy", sa.String(length=7), nullable=False),
        sa.Column("check_name", sa.String(length=64), nullable=False),
        sa.Column(
            "expected",
            sa.Numeric(precision=18, scale=2).with_variant(sa.String(64), "sqlite"),
            nullable=True,
        ),
        sa.Column(
            "actual",
            sa.Numeric(precision=18, scale=2).with_variant(sa.String(64), "sqlite"),
            nullable=True,
        ),
        sa.Column(
            "diff",
            sa.Numeric(precision=18, scale=2).with_variant(sa.String(64), "sqlite"),
            nullable=True,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "open",
                "approved",
                "resolved",
                "dismissed",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("resolved_by", sa.String(length=64), nullable=True),
        sa.ForeignKeyConstraint(
            ["doc_id"], ["documents.id"], name=op.f("fk_reconciliation_issues_doc_id_documents")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reconciliation_issues")),
    )
    op.create_index(
        op.f("ix_reconciliation_issues_doc_id"), "reconciliation_issues", ["doc_id"], unique=False
    )
    op.create_index(
        op.f("ix_reconciliation_issues_fy"), "reconciliation_issues", ["fy"], unique=False
    )
    op.create_table(
        "salary_components",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("doc_id", sa.Integer(), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column(
            "basic",
            sa.Numeric(precision=18, scale=2).with_variant(sa.String(64), "sqlite"),
            nullable=False,
        ),
        sa.Column(
            "hra",
            sa.Numeric(precision=18, scale=2).with_variant(sa.String(64), "sqlite"),
            nullable=False,
        ),
        sa.Column(
            "special_allowance",
            sa.Numeric(precision=18, scale=2).with_variant(sa.String(64), "sqlite"),
            nullable=False,
        ),
        sa.Column(
            "pf",
            sa.Numeric(precision=18, scale=2).with_variant(sa.String(64), "sqlite"),
            nullable=False,
        ),
        sa.Column(
            "prof_tax",
            sa.Numeric(precision=18, scale=2).with_variant(sa.String(64), "sqlite"),
            nullable=False,
        ),
        sa.Column(
            "tds",
            sa.Numeric(precision=18, scale=2).with_variant(sa.String(64), "sqlite"),
            nullable=False,
        ),
        sa.Column(
            "net_pay",
            sa.Numeric(precision=18, scale=2).with_variant(sa.String(64), "sqlite"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["doc_id"], ["documents.id"], name=op.f("fk_salary_components_doc_id_documents")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_salary_components")),
    )
    op.create_index(
        op.f("ix_salary_components_doc_id"), "salary_components", ["doc_id"], unique=False
    )
    op.create_table(
        "transactions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("doc_id", sa.Integer(), nullable=False),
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
        sa.Column("txn_type", sa.String(length=32), nullable=False),
        sa.Column(
            "units",
            sa.Numeric(precision=38, scale=18).with_variant(sa.String(64), "sqlite"),
            nullable=True,
        ),
        sa.Column(
            "price",
            sa.Numeric(precision=38, scale=18).with_variant(sa.String(64), "sqlite"),
            nullable=True,
        ),
        sa.Column(
            "amount",
            sa.Numeric(precision=18, scale=2).with_variant(sa.String(64), "sqlite"),
            nullable=False,
        ),
        sa.Column(
            "fees",
            sa.Numeric(precision=18, scale=2).with_variant(sa.String(64), "sqlite"),
            nullable=False,
        ),
        sa.Column("date", sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(
            ["doc_id"], ["documents.id"], name=op.f("fk_transactions_doc_id_documents")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transactions")),
    )
    op.create_index(op.f("ix_transactions_doc_id"), "transactions", ["doc_id"], unique=False)
    op.create_index(
        op.f("ix_transactions_symbol_or_isin"), "transactions", ["symbol_or_isin"], unique=False
    )
    op.create_table(
        "capital_gains",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("txn_sell_id", sa.Integer(), nullable=False),
        sa.Column("lot_buy_id", sa.Integer(), nullable=False),
        sa.Column(
            "units",
            sa.Numeric(precision=38, scale=18).with_variant(sa.String(64), "sqlite"),
            nullable=False,
        ),
        sa.Column("holding_days", sa.Integer(), nullable=False),
        sa.Column(
            "term",
            sa.Enum("ST", "LT", name="term", native_enum=False, create_constraint=True, length=32),
            nullable=False,
        ),
        sa.Column(
            "gain",
            sa.Numeric(precision=18, scale=2).with_variant(sa.String(64), "sqlite"),
            nullable=False,
        ),
        sa.Column("fy", sa.String(length=7), nullable=False),
        sa.ForeignKeyConstraint(
            ["lot_buy_id"],
            ["transactions.id"],
            name=op.f("fk_capital_gains_lot_buy_id_transactions"),
        ),
        sa.ForeignKeyConstraint(
            ["txn_sell_id"],
            ["transactions.id"],
            name=op.f("fk_capital_gains_txn_sell_id_transactions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_capital_gains")),
    )
    op.create_index(op.f("ix_capital_gains_fy"), "capital_gains", ["fy"], unique=False)
    op.create_index(
        op.f("ix_capital_gains_lot_buy_id"), "capital_gains", ["lot_buy_id"], unique=False
    )
    op.create_index(
        op.f("ix_capital_gains_txn_sell_id"), "capital_gains", ["txn_sell_id"], unique=False
    )
    # ### end Alembic commands ###


def downgrade() -> None:
    # ### commands auto generated by Alembic - please adjust! ###
    op.drop_index(op.f("ix_capital_gains_txn_sell_id"), table_name="capital_gains")
    op.drop_index(op.f("ix_capital_gains_lot_buy_id"), table_name="capital_gains")
    op.drop_index(op.f("ix_capital_gains_fy"), table_name="capital_gains")
    op.drop_table("capital_gains")
    op.drop_index(op.f("ix_transactions_symbol_or_isin"), table_name="transactions")
    op.drop_index(op.f("ix_transactions_doc_id"), table_name="transactions")
    op.drop_table("transactions")
    op.drop_index(op.f("ix_salary_components_doc_id"), table_name="salary_components")
    op.drop_table("salary_components")
    op.drop_index(op.f("ix_reconciliation_issues_fy"), table_name="reconciliation_issues")
    op.drop_index(op.f("ix_reconciliation_issues_doc_id"), table_name="reconciliation_issues")
    op.drop_table("reconciliation_issues")
    op.drop_index(op.f("ix_income_events_fy"), table_name="income_events")
    op.drop_index(op.f("ix_income_events_doc_id"), table_name="income_events")
    op.drop_table("income_events")
    op.drop_index(op.f("ix_deductions_source_doc_id"), table_name="deductions")
    op.drop_index(op.f("ix_deductions_fy"), table_name="deductions")
    op.drop_table("deductions")
    op.drop_table("prices")
    op.drop_table("holdings")
    op.drop_table("documents")
    # ### end Alembic commands ###
