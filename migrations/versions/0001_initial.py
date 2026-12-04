"""initial schema: devices, tags, measurements, alarms

Revision ID: 0001
Revises:
Create Date: 2026-12-01
"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "devices",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(64), nullable=False, unique=True),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("port", sa.Integer, nullable=False, server_default="502"),
        sa.Column("unit_id", sa.Integer, nullable=False, server_default="1"),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("online", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("last_seen", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "tags",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("device_id", sa.Integer,
                  sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("register_type", sa.String(16), nullable=False, server_default="holding"),
        sa.Column("address", sa.Integer, nullable=False),
        sa.Column("data_type", sa.String(16), nullable=False, server_default="uint16"),
        sa.Column("word_order", sa.String(8), nullable=False, server_default="big"),
        sa.Column("scale", sa.Float, nullable=False, server_default="1"),
        sa.Column("offset", sa.Float, nullable=False, server_default="0"),
        sa.Column("unit", sa.String(16), nullable=False, server_default=""),
        sa.Column("deadband", sa.Float, nullable=False, server_default="0"),
        sa.Column("alarm_low", sa.Float),
        sa.Column("alarm_high", sa.Float),
        sa.Column("alarm_hysteresis", sa.Float, nullable=False, server_default="0"),
        sa.UniqueConstraint("device_id", "name", name="uq_tag_device_name"),
    )
    op.create_table(
        "measurements",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tag_id", sa.Integer,
                  sa.ForeignKey("tags.id", ondelete="CASCADE"), nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("value", sa.Float, nullable=False),
        sa.Column("quality", sa.String(16), nullable=False, server_default="good"),
    )
    op.create_index("ix_measurements_tag_ts", "measurements", ["tag_id", "ts"])
    op.create_table(
        "alarms",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tag_id", sa.Integer,
                  sa.ForeignKey("tags.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("value", sa.Float, nullable=False),
        sa.Column("limit", sa.Float, nullable=False),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("acknowledged", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("raised_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("cleared_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_alarms_active", "alarms", ["tag_id", "active"])


def downgrade() -> None:
    op.drop_index("ix_alarms_active", table_name="alarms")
    op.drop_table("alarms")
    op.drop_index("ix_measurements_tag_ts", table_name="measurements")
    op.drop_table("measurements")
    op.drop_table("tags")
    op.drop_table("devices")
