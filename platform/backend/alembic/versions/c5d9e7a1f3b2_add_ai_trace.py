"""add trace_json to ai_generation_records

Revision ID: c5d9e7a1f3b2
Revises: f1b3d5e7a9c1
Create Date: 2026-12-26
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "c5d9e7a1f3b2"
down_revision = "f1b3d5e7a9c1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ai_generation_records",
                  sa.Column("trace_json", sa.JSON(), nullable=True,
                            comment="探索轨迹（逐步目标/动作/结果/错误）"))


def downgrade() -> None:
    op.drop_column("ai_generation_records", "trace_json")
