"""Add generation_run table (agentic design runs with live progress)

Revision ID: 7d3e9a1c5b42
Revises: e8b3a96d4f12
Create Date: 2026-12-02

"""
from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel.sql.sqltypes
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '7d3e9a1c5b42'
down_revision: Union[str, Sequence[str], None] = 'e8b3a96d4f12'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'generationrun',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('owner_id', sa.Uuid(), nullable=False),
        sa.Column('llm_model', sqlmodel.sql.sqltypes.AutoString(length=128), nullable=False),
        sa.Column('schema_mode', sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False),
        sa.Column('step_guard', sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False),
        sa.Column('max_steps', sa.Integer(), nullable=False),
        sa.Column('num_ctx', sa.Integer(), nullable=False),
        sa.Column('title', sqlmodel.sql.sqltypes.AutoString(length=255), nullable=True),
        sa.Column('status', sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('steps', sa.Integer(), nullable=False),
        sa.Column('last_action', sqlmodel.sql.sqltypes.AutoString(length=512), nullable=True),
        sa.Column('outcome', sa.Text(), nullable=True),
        sa.Column('store_model', sa.Boolean(), nullable=False),
        sa.Column('shapes_id', sa.Uuid(), nullable=True),
        sa.Column('shapes_ttl', sa.Text(), nullable=True),
        sa.Column('app_model_id', sa.Uuid(), nullable=True),
        sa.Column('report', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('prov_ttl', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(['owner_id'], ['user.id']),
        sa.ForeignKeyConstraint(['shapes_id'], ['shapesdocument.id']),
        sa.ForeignKeyConstraint(['app_model_id'], ['appmodel.id']),
        sa.PrimaryKeyConstraint('id'),
    )


def downgrade() -> None:
    op.drop_table('generationrun')
