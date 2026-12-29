"""64-bit measurement ids

On PostgreSQL this rewrites the measurements table and locks it meanwhile.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-29
"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _set_type(name: str) -> None:
    # SQLite integers are 64-bit already.
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f"ALTER TABLE measurements ALTER COLUMN id TYPE {name}")
        op.execute(f"ALTER SEQUENCE measurements_id_seq AS {name}")


def upgrade() -> None:
    _set_type("bigint")


def downgrade() -> None:
    _set_type("integer")
