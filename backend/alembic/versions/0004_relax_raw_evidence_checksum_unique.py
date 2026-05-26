"""Relax raw_evidence.checksum unique constraint to non-unique index.

`checksum` 从"内容级去重主键"降级为"内容查询索引"；幂等性主轴改为
(source_system, source_id, evidence_cutoff_date) 双 partial unique index（0003 已建）。

原因见 docs/v0.2/step-2.md §12 D-1。

Revision ID: 0004
Revises: 0003
Create Date: 2026-05-21
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("uq_raw_evidence_checksum", "raw_evidence", type_="unique")
    op.create_index("ix_raw_evidence_checksum", "raw_evidence", ["checksum"])


def downgrade() -> None:
    op.drop_index("ix_raw_evidence_checksum", table_name="raw_evidence")
    op.create_unique_constraint(
        "uq_raw_evidence_checksum", "raw_evidence", ["checksum"]
    )
