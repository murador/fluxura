"""Persist human review decisions for immutable invoice XML versions."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_output_review_gate"
down_revision: Union[str, None] = "0001_invoice_processing_state"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "invoice_output_reviews",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("invoice_id", sa.Integer(), nullable=False),
        sa.Column("xml_path", sa.Text(), nullable=False),
        sa.Column("output_sha256", sa.String(length=64), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("reviewer_id", sa.String(length=128), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('in_attesa', 'approvata', 'rifiutata')",
            name="ck_invoice_output_reviews_decision",
        ),
        sa.CheckConstraint(
            "(decision = 'in_attesa' AND reviewer_id IS NULL AND reviewed_at IS NULL AND reason IS NULL) OR "
            "(decision = 'approvata' AND reviewer_id IS NOT NULL AND reviewed_at IS NOT NULL AND reason IS NULL) OR "
            "(decision = 'rifiutata' AND reviewer_id IS NOT NULL AND reviewed_at IS NOT NULL "
            "AND reason IS NOT NULL AND length(trim(reason)) > 0)",
            name="ck_invoice_output_reviews_audit_fields",
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id"],
            ["invoice_processing_state.invoice_id"],
            name="fk_invoice_output_reviews_invoice_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_invoice_output_reviews"),
        sa.UniqueConstraint(
            "invoice_id",
            "output_sha256",
            name="uq_invoice_output_reviews_invoice_sha256",
        ),
    )
    op.create_index(
        "ix_invoice_output_reviews_invoice_id",
        "invoice_output_reviews",
        ["invoice_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_invoice_output_reviews_invoice_id", table_name="invoice_output_reviews")
    op.drop_table("invoice_output_reviews")
