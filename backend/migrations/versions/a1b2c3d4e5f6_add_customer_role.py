"""add_customer_role

Revision ID: a1b2c3d4e5f6
Revises: f24e39c7de27
Create Date: 2026-11-28 19:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, Sequence[str], None] = 'f24e39c7de27'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add role column and check constraint to customer table."""
    op.add_column(
        'customer',
        sa.Column('role', sa.String(length=20), server_default='USER', nullable=False),
    )
    op.create_check_constraint(
        'chk_customer_role',
        'customer',
        "role IN ('USER', 'ADMIN')",
    )


def downgrade() -> None:
    """Remove role column and check constraint from customer table."""
    op.drop_constraint('chk_customer_role', 'customer', type_='check')
    op.drop_column('customer', 'role')
