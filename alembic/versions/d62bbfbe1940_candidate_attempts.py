"""candidate_attempts

Revision ID: d62bbfbe1940
Revises: 81f9df21dab2
Create Date: 2026-12-02 19:45:33.933985

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd62bbfbe1940'
down_revision: Union[str, None] = '81f9df21dab2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'examination_candidates',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('examination_id', sa.Uuid(), nullable=False),
        sa.Column('registration_number', sa.String(length=50), nullable=False),
        sa.Column('full_name', sa.String(length=255), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['examination_id'], ['examinations.id'], ondelete='CASCADE'),
        sa.UniqueConstraint('examination_id', 'registration_number', name='uq_candidate_exam_reg'),
    )
    op.create_index(
        op.f('ix_examination_candidates_examination_id'),
        'examination_candidates',
        ['examination_id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_examination_candidates_registration_number'),
        'examination_candidates',
        ['registration_number'],
        unique=False,
    )
    op.add_column('examination_attempts', sa.Column('candidate_id', sa.Uuid(), nullable=True))
    op.create_foreign_key(
        'fk_examination_attempts_candidate',
        'examination_attempts',
        'examination_candidates',
        ['candidate_id'],
        ['id'],
        ondelete='CASCADE',
    )
    op.create_index(
        op.f('ix_examination_attempts_candidate_id'),
        'examination_attempts',
        ['candidate_id'],
        unique=False,
    )
    op.alter_column(
        'examination_attempts',
        'student_id',
        existing_type=sa.Uuid(),
        nullable=True,
    )
    op.alter_column(
        'examination_violations',
        'student_id',
        existing_type=sa.Uuid(),
        nullable=True,
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_examination_attempts_candidate_id'), table_name='examination_attempts')
    op.drop_constraint(
        'fk_examination_attempts_candidate',
        'examination_attempts',
        type_='foreignkey',
    )
    op.drop_column('examination_attempts', 'candidate_id')
    op.drop_index(
        op.f('ix_examination_candidates_registration_number'),
        table_name='examination_candidates',
    )
    op.drop_index(
        op.f('ix_examination_candidates_examination_id'),
        table_name='examination_candidates',
    )
    op.drop_table('examination_candidates')
    op.alter_column(
        'examination_attempts',
        'student_id',
        existing_type=sa.Uuid(),
        nullable=False,
    )
    op.alter_column(
        'examination_violations',
        'student_id',
        existing_type=sa.Uuid(),
        nullable=False,
    )
