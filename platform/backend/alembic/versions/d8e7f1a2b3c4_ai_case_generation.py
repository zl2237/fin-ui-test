"""ai case generation: llm_configs / ai_generation_records / test_cases 草稿状态

Revision ID: d8e7f1a2b3c4
Revises: c4d5e6f7a8b9
Create Date: 2026-12-25 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'd8e7f1a2b3c4'
down_revision: Union[str, Sequence[str], None] = 'c4d5e6f7a8b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # 1) 项目级 LLM 配置（AI 用例生成驱动模型，一项目一配置）
    op.create_table(
        'llm_configs',
        sa.Column('id', sa.Integer(), nullable=False, comment='主键ID'),
        sa.Column('project_id', sa.Integer(), nullable=False, comment='所属项目ID'),
        sa.Column('provider', sa.String(length=30), nullable=False, server_default='deepseek',
                  comment='服务商标识：deepseek / openai_compatible'),
        sa.Column('model_name', sa.String(length=100), nullable=False, server_default='deepseek-chat', comment='模型名'),
        sa.Column('base_url', sa.String(length=200), nullable=False,
                  server_default='https://api.deepseek.com/v1', comment='OpenAI 兼容 API 地址'),
        sa.Column('api_key', sa.Text(), nullable=False, comment='API Key（调用凭据，出参屏蔽）'),
        sa.Column('enabled', sa.Boolean(), nullable=True, server_default='1', comment='是否启用'),
        sa.Column('created_at', sa.DateTime(), nullable=True, comment='创建时间'),
        sa.Column('updated_at', sa.DateTime(), nullable=True, comment='最近更新时间'),
        sa.Column('created_by', sa.Integer(), nullable=True, comment='创建人 user_id'),
        sa.Column('updated_by', sa.Integer(), nullable=True, comment='更新人 user_id'),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', name='uq_llm_config_project'),
    )
    op.create_index('ix_llm_configs_id', 'llm_configs', ['id'])
    op.create_index('ix_llm_configs_project_id', 'llm_configs', ['project_id'])

    # 2) AI 用例生成记录（browser-use 探索 → 草稿用例全链路留痕）
    op.create_table(
        'ai_generation_records',
        sa.Column('id', sa.Integer(), nullable=False, comment='主键ID'),
        sa.Column('project_id', sa.Integer(), nullable=False, comment='所属项目ID'),
        sa.Column('env_id', sa.Integer(), nullable=True, comment='探索用环境ID（取 base_url 入口）'),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='running',
                  comment='状态：running / success / failed'),
        sa.Column('task', sa.Text(), nullable=False, comment='用户输入的自然语言测试任务'),
        sa.Column('case_name', sa.String(length=200), nullable=True, comment='生成用例名（Agent 命名，预览用）'),
        sa.Column('result', sa.JSON(), nullable=True, comment='Agent 结构化输出快照'),
        sa.Column('error', sa.Text(), nullable=True, comment='失败原因'),
        sa.Column('steps_used', sa.Integer(), nullable=True, comment='Agent 实际执行步数'),
        sa.Column('duration_s', sa.Integer(), nullable=True, comment='总耗时秒数'),
        sa.Column('case_id', sa.Integer(), nullable=True, comment='生成的草稿用例ID（转正后保留溯源）'),
        sa.Column('created_at', sa.DateTime(), nullable=True, comment='创建时间'),
        sa.Column('created_by', sa.Integer(), nullable=True, comment='发起人 user_id'),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ),
        sa.ForeignKeyConstraint(['env_id'], ['environments.id'], ),
        sa.ForeignKeyConstraint(['case_id'], ['test_cases.id'], ),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_ai_generation_records_id', 'ai_generation_records', ['id'])
    op.create_index('ix_ai_generation_records_project_id', 'ai_generation_records', ['project_id'])

    # 3) test_cases 增加草稿状态与来源（存量行统一为 confirmed/manual）
    op.add_column('test_cases',
                  sa.Column('case_status', sa.String(length=20), nullable=False, server_default='confirmed',
                            comment='用例状态：confirmed 正式用例 / draft AI 生成草稿（转正前不可执行）'))
    op.add_column('test_cases',
                  sa.Column('source', sa.String(length=20), nullable=False, server_default='manual',
                            comment='用例来源：manual 手工创建 / ai AI 生成（溯源字段）'))
    op.create_index('ix_test_cases_case_status', 'test_cases', ['case_status'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_test_cases_case_status', table_name='test_cases')
    op.drop_column('test_cases', 'source')
    op.drop_column('test_cases', 'case_status')
    op.drop_index('ix_ai_generation_records_project_id', table_name='ai_generation_records')
    op.drop_index('ix_ai_generation_records_id', table_name='ai_generation_records')
    op.drop_table('ai_generation_records')
    op.drop_index('ix_llm_configs_project_id', table_name='llm_configs')
    op.drop_index('ix_llm_configs_id', table_name='llm_configs')
    op.drop_table('llm_configs')
