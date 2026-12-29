"""AI 生成记录加「生成模式」mode 列（codegen 脚本转化模式上线）

explore = 浏览器探索（默认，存量记录全是此模式）/ codegen = 脚本转化。
NOT NULL + 服务端默认值 explore，向前兼容：发版那一刻旧代码还在跑，
它新建记录时不写这一列，按 explore 算。

Revision ID: b2c4d6e8f1a3
Revises: c5d9e7a1f3b2
Create Date: 2026-12-29
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'b2c4d6e8f1a3'
down_revision = 'c5d9e7a1f3b2'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        'ai_generation_records',
        sa.Column('mode', sa.String(20), nullable=False, server_default='explore',
                  comment='生成模式：explore 浏览器探索 / codegen 脚本转化'),
    )


def downgrade() -> None:
    op.drop_column('ai_generation_records', 'mode')
