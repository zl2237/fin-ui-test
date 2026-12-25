"""项目表加「归属人」owner_id（安全加固 R3，与 fin-api-test e729cef 同源）

此前授权只有「登录 / 管理员」两级：任何一个成员都能删任何项目、任何环境（审计 SEC-04）。
现在「会伤到整个项目」的事只有管理员和项目的创建人能做。

存量项目的归属按创建人回填——创建人还在的归创建人，没有记录创建人、或创建人已经不在的
归第一个管理员。可空列，旧代码不读；迁移之后、重启之前旧代码建的项目归属是空的，
应用按创建人兜底。

Revision ID: f1b3d5e7a9c1
Revises: e9a2c4d6b8f0
Create Date: 2026-12-25
"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = 'f1b3d5e7a9c1'
down_revision = 'e9a2c4d6b8f0'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        'projects',
        sa.Column('owner_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=True,
                  comment='项目归属人 user_id（迁移回填自创建人）'),
    )
    conn = op.get_bind()
    # 回填：创建人还在的归创建人；创建人不在（或没记创建人）的归第一个管理员
    conn.execute(sa.text("""
        UPDATE projects p
        LEFT JOIN users c ON c.id = p.created_by
        LEFT JOIN users a ON a.role = 'admin'
        SET p.owner_id = CASE WHEN c.id IS NOT NULL THEN p.created_by
                              ELSE (SELECT MIN(a2.id) FROM users a2 WHERE a2.role = 'admin') END
    """))


def downgrade() -> None:
    op.drop_column('projects', 'owner_id')
