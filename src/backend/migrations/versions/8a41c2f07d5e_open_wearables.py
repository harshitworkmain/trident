"""open wearables: device kind and profile, vendor cloud links

Revision ID: 8a41c2f07d5e
Revises: ec4472fc90c9
Create Date: 2026-12-22 18:40:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = '8a41c2f07d5e'
down_revision = 'ec4472fc90c9'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('devices', schema=None) as batch_op:
        batch_op.add_column(sa.Column('kind', sa.String(length=16), nullable=False, server_default='band'))
        batch_op.add_column(sa.Column('profile', sa.JSON(), nullable=False, server_default='{}'))
    op.create_table(
        'wearable_links',
        sa.Column('device_id', sa.String(length=64), nullable=False),
        sa.Column('provider', sa.String(length=32), nullable=False),
        sa.Column('refresh_token', sa.Text(), nullable=False),
        sa.Column('synced_to', sa.DateTime(), nullable=True),
        sa.Column('error', sa.String(length=256), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('device_id'))


def downgrade() -> None:
    op.drop_table('wearable_links')
    with op.batch_alter_table('devices', schema=None) as batch_op:
        batch_op.drop_column('profile')
        batch_op.drop_column('kind')
