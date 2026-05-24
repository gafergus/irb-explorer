"""branding tables

Revision ID: 0009
Revises: 0007_document_kind_width
Create Date: 2026-05-24
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0007_document_kind_width"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "brand_kit_versions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("source_guidelines_url", sa.Text(), nullable=True),
        sa.Column("extracted_at", sa.DateTime(), nullable=False),
        sa.Column("extracted_by", sa.String(128), nullable=True),
        sa.Column("raw_kit", sa.JSON(), nullable=False),
        sa.Column("applied_kit", sa.JSON(), nullable=False),
        sa.Column("contrast_report", sa.JSON(), nullable=False),
        sa.Column("llm_call_id", sa.String(36), sa.ForeignKey("llm_calls.id"), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(), nullable=True),
        sa.Column("confirmed_by", sa.String(128), nullable=True),
    )
    op.create_table(
        "institution_brand",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("active_version_id", sa.Integer(), sa.ForeignKey("brand_kit_versions.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "brand_assets",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("version_id", sa.Integer(), sa.ForeignKey("brand_kit_versions.id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("mime_type", sa.String(64), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("brand_assets")
    op.drop_table("institution_brand")
    op.drop_table("brand_kit_versions")
