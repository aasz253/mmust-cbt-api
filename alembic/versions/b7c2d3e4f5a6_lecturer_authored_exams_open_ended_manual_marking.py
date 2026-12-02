"""lecturer authored exams, open ended marking and per question marks

Revision ID: b7c2d3e4f5a6
Revises: d62bbfbe1940
Create Date: 2026-12-02 21:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b7c2d3e4f5a6'
down_revision: Union[str, None] = 'd62bbfbe1940'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Candidate identity is captured on the attempt itself (name + registration
    # number submitted with the exam form) instead of a separate candidate table.
    op.add_column('examination_attempts', sa.Column('candidate_full_name', sa.String(length=255), nullable=True))
    op.add_column('examination_attempts', sa.Column('candidate_registration_number', sa.String(length=50), nullable=True))
    op.create_unique_constraint(
        'uq_attempt_exam_candidate_reg',
        'examination_attempts',
        ['examination_id', 'candidate_registration_number'],
    )

    op.add_column('student_answers', sa.Column('answer_text', sa.Text(), nullable=True))
    op.add_column('student_answers', sa.Column('awarded_marks', sa.Integer(), nullable=True))

    op.add_column('questions', sa.Column('question_type', sa.String(length=20), server_default='mcq', nullable=False))
    op.add_column('questions', sa.Column('marks', sa.Integer(), server_default='1', nullable=False))

    # The old candidate_id + unique constraint from the d62bbfbe1940 migration
    # are replaced by the candidate identity fields on the attempt.
    op.drop_column('examination_attempts', 'candidate_id')


def downgrade() -> None:
    op.add_column('examination_attempts', sa.Column('candidate_id', sa.Uuid(), nullable=True))
    op.drop_constraint('uq_attempt_exam_candidate_reg', 'examination_attempts', type_='unique')
    op.drop_column('examination_attempts', 'candidate_registration_number')
    op.drop_column('examination_attempts', 'candidate_full_name')

    op.drop_column('student_answers', 'awarded_marks')
    op.drop_column('student_answers', 'answer_text')

    op.drop_column('questions', 'marks')
    op.drop_column('questions', 'question_type')
