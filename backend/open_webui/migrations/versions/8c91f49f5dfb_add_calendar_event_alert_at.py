"""add calendar_event alert_at

Revision ID: 8c91f49f5dfb
Revises: d8f2a6c41e7b
Create Date: 2026-12-06 11:58:52

alert_at (epoch nanoseconds) is when an event's reminder is due: meta.alert_minutes before it
starts, or CALENDAR_ALERT_LOOKAHEAD_MINUTES when the event has none. It is null once the reminder
is sent or when it is off, so the alert poll reads only the reminders that are due. Events that
have not started yet are filled in.
"""

import os
import time
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = '8c91f49f5dfb'
down_revision: str | None = 'd8f2a6c41e7b'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


calendar_event = sa.table(
    'calendar_event',
    sa.column('id', sa.Text()),
    sa.column('start_at', sa.BigInteger()),
    sa.column('meta', sa.JSON()),
    sa.column('is_cancelled', sa.Boolean()),
    sa.column('alert_at', sa.BigInteger()),
)


def upgrade() -> None:
    op.add_column('calendar_event', sa.Column('alert_at', sa.BigInteger(), nullable=True))
    op.create_index('ix_calendar_event_alert_at', 'calendar_event', ['alert_at'], unique=False)

    if context.is_offline_mode():
        return
    default_minutes = int(os.getenv('CALENDAR_ALERT_LOOKAHEAD_MINUTES', '10'))
    conn = op.get_bind()
    rows = conn.execute(
        sa.select(calendar_event.c.id, calendar_event.c.start_at, calendar_event.c.meta).where(
            calendar_event.c.start_at >= time.time_ns(), calendar_event.c.is_cancelled == sa.false()
        )
    ).all()
    for row in rows:
        meta = row.meta or {}
        minutes = meta.get('alert_minutes')
        if not isinstance(minutes, (int, float)):
            minutes = default_minutes
        if minutes < 0 or meta.get('alerted_at') == row.start_at:
            continue
        conn.execute(
            sa.update(calendar_event)
            .where(calendar_event.c.id == row.id)
            .values(alert_at=row.start_at - int(minutes * 60 * 1_000_000_000))
        )


def downgrade() -> None:
    op.drop_index('ix_calendar_event_alert_at', table_name='calendar_event')
    op.drop_column('calendar_event', 'alert_at')
