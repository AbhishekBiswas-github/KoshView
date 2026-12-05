"""holdings statements, and the rest of a salary slip

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SALARY_MONEY = (
    "conveyance_allowance",
    "other_earnings",
    "other_deductions",
    "gross",
    "total_deductions",
)


def _money() -> sa.types.TypeEngine:
    return sa.Numeric(precision=18, scale=2).with_variant(sa.String(64), "sqlite")


def _quantity() -> sa.types.TypeEngine:
    return sa.Numeric(precision=38, scale=18).with_variant(sa.String(64), "sqlite")


def _doc_columns() -> list:
    return [
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("doc_id", sa.Integer(), nullable=False),
    ]


def upgrade() -> None:
    op.add_column("salary_components", sa.Column("employer", sa.String(128), nullable=True))
    for name in _SALARY_MONEY:
        op.add_column(
            "salary_components", sa.Column(name, _money(), server_default="0", nullable=False)
        )
    op.add_column("salary_components", sa.Column("other_lines", sa.JSON(), nullable=True))

    op.create_table(
        "holding_statements",
        *_doc_columns(),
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
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("invested", _money(), nullable=False),
        sa.Column("value", _money(), nullable=False),
        sa.Column("reported_xirr", _quantity(), nullable=True),
        sa.ForeignKeyConstraint(
            ["doc_id"], ["documents.id"], name="fk_holding_statements_doc_id_documents"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_holding_statements"),
    )
    op.create_index("ix_holding_statements_doc_id", "holding_statements", ["doc_id"])

    op.create_table(
        "reported_holdings",
        *_doc_columns(),
        sa.Column("statement_id", sa.Integer(), nullable=False),
        sa.Column("symbol_or_isin", sa.String(64), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("sub_category", sa.String(64), nullable=True),
        sa.Column("amc", sa.String(128), nullable=True),
        sa.Column("platform", sa.String(64), nullable=True),
        sa.Column("folio_last4", sa.String(4), nullable=True),
        sa.Column("units", _quantity(), nullable=False),
        sa.Column("avg_cost", _quantity(), nullable=False),
        sa.Column("invested", _money(), nullable=False),
        sa.Column("price", _quantity(), nullable=False),
        sa.Column("value", _money(), nullable=False),
        sa.Column("reported_xirr", _quantity(), nullable=True),
        sa.ForeignKeyConstraint(
            ["doc_id"], ["documents.id"], name="fk_reported_holdings_doc_id_documents"
        ),
        sa.ForeignKeyConstraint(
            ["statement_id"],
            ["holding_statements.id"],
            name="fk_reported_holdings_statement_id_holding_statements",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_reported_holdings"),
    )
    op.create_index("ix_reported_holdings_doc_id", "reported_holdings", ["doc_id"])
    op.create_index("ix_reported_holdings_statement_id", "reported_holdings", ["statement_id"])


def downgrade() -> None:
    op.drop_table("reported_holdings")
    op.drop_table("holding_statements")
    with op.batch_alter_table("salary_components") as batch:
        batch.drop_column("other_lines")
        for name in (*reversed(_SALARY_MONEY), "employer"):
            batch.drop_column(name)
