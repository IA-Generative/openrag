"""merge the fork's head into the 2.3.8 head

Revision ID: b8c9d0e1f2a4
Revises: a7b8c9d0e1f3, 335031c96fd2
Create Date: 2026-12-26 00:00:00.000000

Fork-only, same reasoning as ``c6bd76e44f0c``: production is on the fork's
lineage, so 2.3.8's new revisions (up to ``335031c96fd2``) join it through a
merge instead of a re-parenting.
"""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "b8c9d0e1f2a4"
down_revision: str | Sequence[str] | None = ("a7b8c9d0e1f3", "335031c96fd2")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""


def downgrade() -> None:
    """Downgrade schema."""
