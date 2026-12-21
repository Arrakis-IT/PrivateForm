"""Add token_version to doctors and delete clear-text email link tokens

The schema change is additive: the previous app version keeps working with it,
so the migration can run before the new version starts.

Existing verification and password reset tokens are deleted because they are
stored in clear text and the new version only accepts hashed ones. Affected
users can request a new link from /resend-verification or /forgot-password.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-21
"""
from alembic import op
import sqlalchemy as sa

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('doctors', sa.Column('token_version', sa.Integer(), nullable=False, server_default='0'))
    op.execute("DELETE FROM verification_tokens")
    op.execute("DELETE FROM password_reset_tokens")


def downgrade() -> None:
    # Deleted tokens cannot be restored
    op.drop_column('doctors', 'token_version')
