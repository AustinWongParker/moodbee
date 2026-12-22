"""Sign-in limits that survive restarts (security review).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-22 18:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('sign_in_event',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('email_key', sa.String(length=64), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint("kind IN ('sent', 'failed')", name=op.f('ck_sign_in_event_kind')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_sign_in_event'))
    )
    with op.batch_alter_table('sign_in_event', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_sign_in_event_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_sign_in_event_email_key'), ['email_key'], unique=False)


def downgrade():
    with op.batch_alter_table('sign_in_event', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_sign_in_event_email_key'))
        batch_op.drop_index(batch_op.f('ix_sign_in_event_created_at'))
    op.drop_table('sign_in_event')
