"""automation triggers and actions

Revision ID: 68fed817af47
Revises: c4e1a7f9b2d3
Create Date: 2026-11-30 18:52:40

Moves automation data from the flat {prompt, model_id, rrule, machine|terminal, target, webhook}
to {triggers: [...], action: {...}}, adds the `state` column a code action keeps between runs, and
adds `automation_run.output`: what a code run printed and returned.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = '68fed817af47'
down_revision: str | None = 'c4e1a7f9b2d3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


automation = sa.table('automation', sa.column('id', sa.Text()), sa.column('data', sa.JSON()))


def to_new(data: dict) -> dict:
    if 'action' in data:
        return data
    triggers = []
    if data.get('rrule'):
        triggers.append({'type': 'schedule', 'rrule': data['rrule']})
    if data.get('webhook'):
        triggers.append({'type': 'webhook', **data['webhook']})
    return {
        'triggers': triggers,
        'action': {
            'type': 'prompt',
            'prompt': data.get('prompt', ''),
            'model_id': data.get('model_id', ''),
            'machine': data.get('machine') or data.get('terminal'),
            'target': data.get('target'),
        },
    }


def to_old(data: dict) -> dict | None:
    """The flat shape, or None for a code action, which the old shape can't hold."""
    action = data.get('action')
    if action is None:
        return data
    if action.get('type') != 'prompt':
        return None
    triggers = data.get('triggers') or []
    rrule = next((t['rrule'] for t in triggers if t.get('type') == 'schedule'), '')
    webhook = next(({k: v for k, v in t.items() if k != 'type'} for t in triggers if t.get('type') == 'webhook'), None)
    return {
        'prompt': action.get('prompt', ''),
        'model_id': action.get('model_id', ''),
        'rrule': rrule,
        'machine': action.get('machine'),
        'target': action.get('target'),
        'webhook': webhook,
    }


def upgrade() -> None:
    op.add_column('automation', sa.Column('state', sa.JSON(), nullable=True))
    op.add_column('automation_run', sa.Column('output', sa.Text(), nullable=True))
    if context.is_offline_mode():
        return
    conn = op.get_bind()
    for row in conn.execute(sa.select(automation.c.id, automation.c.data)).all():
        conn.execute(sa.update(automation).where(automation.c.id == row.id).values(data=to_new(row.data or {})))


def downgrade() -> None:
    if not context.is_offline_mode():
        conn = op.get_bind()
        for row in conn.execute(sa.select(automation.c.id, automation.c.data)).all():
            old = to_old(row.data or {})
            if old is None:
                conn.execute(sa.text('DELETE FROM automation_run WHERE automation_id = :id'), {'id': row.id})
                conn.execute(sa.delete(automation).where(automation.c.id == row.id))
            else:
                conn.execute(sa.update(automation).where(automation.c.id == row.id).values(data=old))
    op.drop_column('automation_run', 'output')
    op.drop_column('automation', 'state')
