"""Create persistent invoice processing state."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_invoice_processing_state"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Keep lifecycle state separate from source invoice tables so the migration
    # does not take ownership of schemas populated by external systems.
    op.create_table(
        "invoice_processing_state",
        sa.Column("invoice_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("xml_path", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('estratta', 'calcolata', 'xml_generato', 'verificata', "
            "'errore_validazione', 'inviata', 'errore')",
            name="ck_invoice_processing_state_status",
        ),
        sa.PrimaryKeyConstraint("invoice_id", name="pk_invoice_processing_state"),
    )
    op.create_index(
        "ix_invoice_processing_state_status",
        "invoice_processing_state",
        ["status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_invoice_processing_state_status", table_name="invoice_processing_state")
    op.drop_table("invoice_processing_state")
