"""Pays et monnaie des annonces proposées, pays des annonces : ouverture hors du Cameroun.

Les annonces existantes sont locales : leur pays devient CM.

Revision ID: 0005_listing_country
Revises: 0004_sample_photos
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005_listing_country"
down_revision: Union[str, None] = "0004_sample_photos"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("properties", sa.Column("country", sa.String(2), nullable=True))
    op.execute("UPDATE properties SET country = 'CM' WHERE country IS NULL")
    op.create_index("ix_properties_country", "properties", ["country"])
    op.add_column("listing_submissions", sa.Column("country", sa.String(2), nullable=True))
    op.add_column("listing_submissions", sa.Column("currency", sa.String(3), nullable=True))


def downgrade() -> None:
    op.drop_column("listing_submissions", "currency")
    op.drop_column("listing_submissions", "country")
    op.drop_index("ix_properties_country", table_name="properties")
    op.drop_column("properties", "country")
