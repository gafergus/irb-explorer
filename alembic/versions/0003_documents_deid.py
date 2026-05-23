"""documents: add de-identification columns

Revision ID: 0003_documents_deid
Revises: 0002_llm_calls
Create Date: 2026-04-25

"""
from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_documents_deid"
down_revision: Union[str, None] = "0002_llm_calls"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("documents") as batch:
        batch.add_column(sa.Column("deidentified_path", sa.Text(), nullable=True))
        batch.add_column(
            sa.Column(
                "deid_status",
                sa.String(length=24),
                nullable=False,
                server_default="pending",
            )
        )
        batch.add_column(sa.Column("deid_error", sa.Text(), nullable=True))
        batch.add_column(sa.Column("presidio_span_count", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("llm_added_span_count", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("documents") as batch:
        batch.drop_column("llm_added_span_count")
        batch.drop_column("presidio_span_count")
        batch.drop_column("deid_error")
        batch.drop_column("deid_status")
        batch.drop_column("deidentified_path")
