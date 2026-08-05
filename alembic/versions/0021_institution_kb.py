"""Institution knowledge base — the institution's own SOPs and past decisions.

Two tables, and one boundary that must not blur:

    corpus/         is KEYED and DETERMINISTIC — federal regulation, pinned,
                    resolved by section id.
    institution_kb  is RETRIEVED and PROBABILISTIC — this office's own
                    practice, resolved by similarity.

Different tables, different loaders, different prompt blocks, different UI
treatment. They never mix, and retrieval never touches the regulatory corpus
(design.md explicitly lists "vector RAG over the regulatory corpus" under What
Not to Build, and that stands).

``kb_chunks.embedding`` is raw float32 bytes rather than a JSON array: 4-6x
smaller and no parse on every index build. Similarity is a brute-force numpy
matmul, which is the correct algorithm at institution scale (thousands of
chunks, sub-millisecond) — not a compromise. sqlite-vec is not an option at
all: the frozen CPython PyInstaller ships was built without
``--enable-loadable-sqlite-extensions``, so it can load no SQLite extension.
pgvector would fork the product, since SQLite is the shipping artifact.

Retention: KB documents are institution assets with no study closure to anchor
to, so the sweeper deliberately ignores them. Manual delete only. Stated
explicitly in retention/sweeper.py so a table it skips is a decision rather
than an oversight.

Revision ID: 0021_institution_kb
Revises: 0020_element_feedback
Create Date: 2026-08-04
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0021_institution_kb"
down_revision = "0020_element_feedback"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "kb_documents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("title", sa.String(255), nullable=False),
        # sop | past_determination | precedent | board_convention | other
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("original_path", sa.Text(), nullable=False),
        sa.Column("parsed_path", sa.Text(), nullable=True),
        sa.Column("deidentified_path", sa.Text(), nullable=True),
        sa.Column(
            "parse_status", sa.String(16), nullable=False, server_default="pending"
        ),
        sa.Column("parse_error", sa.Text(), nullable=True),
        sa.Column(
            "deid_status", sa.String(24), nullable=False, server_default="pending"
        ),
        sa.Column("deid_error", sa.Text(), nullable=True),
        sa.Column("effective_date", sa.DateTime(), nullable=True),
        sa.Column(
            "superseded_by_id",
            sa.String(36),
            sa.ForeignKey("kb_documents.id"),
            nullable=True,
        ),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "uploaded_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_kb_documents_active_kind", "kb_documents", ["active", "kind"])

    op.create_table(
        "kb_chunks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "kb_document_id",
            sa.String(36),
            sa.ForeignKey("kb_documents.id"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("heading", sa.String(512), nullable=True),
        sa.Column("page", sa.Integer(), nullable=True),
        # DE-IDENTIFIED chunk text. An ORM column, not a telemetry field —
        # PROSE_FIELD_NAMES governs signal event models only, exactly as
        # stipulations.text and findings.finding_text do today. Do not "fix".
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("char_count", sa.Integer(), nullable=False),
        # float32 vector as raw bytes; NULL until an embedding pack exists.
        sa.Column("embedding", sa.LargeBinary(), nullable=True),
        sa.Column("embedding_dim", sa.Integer(), nullable=True),
        sa.Column("embedding_model", sa.String(64), nullable=True),
        sa.Column("embedding_model_version", sa.String(32), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("kb_document_id", "seq", name="uq_kb_chunks_seq"),
    )
    op.create_index("ix_kb_chunks_document", "kb_chunks", ["kb_document_id"])
    op.create_index("ix_kb_chunks_content_sha256", "kb_chunks", ["content_sha256"])


def downgrade() -> None:
    op.drop_index("ix_kb_chunks_content_sha256", table_name="kb_chunks")
    op.drop_index("ix_kb_chunks_document", table_name="kb_chunks")
    op.drop_table("kb_chunks")
    op.drop_index("ix_kb_documents_active_kind", table_name="kb_documents")
    op.drop_table("kb_documents")
