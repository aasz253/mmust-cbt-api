"""candidate pins issued by lecturers per examination

Revision ID: c7d8e9f0a1b2
Revises: b7c2d3e4f5a6
Create Date: 2026-12-10 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c7d8e9f0a1b2'
down_revision: Union[str, None] = 'b7c2d3e4f5a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'candidate_pins',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('examination_id', sa.Uuid(), nullable=False),
        sa.Column('registration_number', sa.String(length=50), nullable=False),
        sa.Column('pin_hash', sa.String(length=255), nullable=False),
        sa.ForeignKeyConstraint(['examination_id'], ['examinations.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('examination_id', 'registration_number', name='uq_candidate_pin_exam_reg'),
    )
    op.create_index(
        op.f('ix_candidate_pins_examination_id'),
        'candidate_pins', ['examination_id'], unique=False,
    )
    op.create_index(
        op.f('ix_candidate_pins_registration_number'),
        'candidate_pins', ['registration_number'], unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_candidate_pins_registration_number'), table_name='candidate_pins')
    op.drop_index(op.f('ix_candidate_pins_examination_id'), table_name='candidate_pins')
    op.drop_table('candidate_pins')
