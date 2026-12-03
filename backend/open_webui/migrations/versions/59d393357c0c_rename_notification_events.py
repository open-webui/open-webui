"""rename notification events

Revision ID: 59d393357c0c
Revises: 7a0951ce0fe5
Create Date: 2026-12-01 00:35:45

Renames the event names stored in users' notification targets and in inbox notifications
to the past-tense names: chat.finished -> chat.response_completed, and so on.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = '59d393357c0c'
down_revision: str | None = '7a0951ce0fe5'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


RENAMES = {
    'chat.finished': 'chat.response_completed',
    'chat.failed': 'chat.response_failed',
    'channel.message': 'channel.message_posted',
    'calendar.alert': 'calendar.alert_triggered',
}

user = sa.table('user', sa.column('id', sa.Text()), sa.column('settings', sa.JSON()))
notification = sa.table('notification', sa.column('event_type', sa.Text()))


def rename(renames: dict[str, str]) -> None:
    if context.is_offline_mode():
        return
    conn = op.get_bind()
    for old, new in renames.items():
        conn.execute(sa.update(notification).where(notification.c.event_type == old).values(event_type=new))
    for row in conn.execute(sa.select(user.c.id, user.c.settings)).all():
        if not isinstance(row.settings, dict):
            continue
        notifications = row.settings.get('notifications')
        if not isinstance(notifications, dict):
            continue
        targets = notifications.get('targets')
        if not isinstance(targets, list):
            continue
        changed = False
        for target in targets:
            if isinstance(target, dict) and isinstance(target.get('events'), list):
                events = [renames.get(event, event) for event in target['events']]
                if events != target['events']:
                    target['events'] = events
                    changed = True
        if changed:
            conn.execute(sa.update(user).where(user.c.id == row.id).values(settings=row.settings))


def upgrade() -> None:
    rename(RENAMES)


def downgrade() -> None:
    rename({new: old for old, new in RENAMES.items()})
