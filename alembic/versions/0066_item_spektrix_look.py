"""CC-328: when a found item last had its pages checked for Spektrix Link dates, so each item gets that look once.

Revision ID: 0066
Revises: 0065
Create Date: 2026-11-30
"""
from alembic import op
import sqlalchemy as sa

revision = '0066'
down_revision = '0065'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # One new nullable column: no existing row is rewritten (they read NULL, "not looked at yet"). The API (culture_app) can't
    # change the schema, so it is a migration. Reversible: the downgrade drops the column. The site doesn't read it.
    op.add_column('discovered_items', sa.Column('spektrix_looked_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('discovered_items', 'spektrix_looked_at')
