"""merge the fork's head into the 2.3.5 head

Revision ID: a7b8c9d0e1f3
Revises: c6bd76e44f0c, f3a4b5c6d7e8
Create Date: 2026-11-23 00:00:00.000000

Fork-only, same reasoning as ``c6bd76e44f0c``: the fork's head (where
production already is) stays put, and 2.3.5's new revisions (up to
``f3a4b5c6d7e8``) join it through a merge instead of a re-parenting.
"""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "a7b8c9d0e1f3"
down_revision: str | Sequence[str] | None = ("c6bd76e44f0c", "f3a4b5c6d7e8")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""


def downgrade() -> None:
    """Downgrade schema."""
