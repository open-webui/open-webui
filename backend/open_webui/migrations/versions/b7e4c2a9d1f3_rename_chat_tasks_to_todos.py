"""rename chat tasks to todos

Revision ID: b7e4c2a9d1f3
Revises: 96798982c779
Create Date: 2026-12-04 00:00:00

The checklist a model keeps in a chat becomes to-dos (create_todos / update_todo). Renames the
chat.tasks column, and the "tasks" built-in tool switch saved in each model's meta, the admin model
defaults and the interface visibility settings.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op
from open_webui.internal.db import JSONField

revision: str = 'b7e4c2a9d1f3'
down_revision: str | None = '96798982c779'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# model.meta is JSON kept in a TEXT column (JSONField); config.value is a native JSON column.
model = sa.table('model', sa.column('id', sa.Text()), sa.column('meta', JSONField()))
config = sa.table('config', sa.column('key', sa.Text()), sa.column('value', sa.JSON()))


def rename_key(mapping: dict, old: str, new: str) -> bool:
    if not isinstance(mapping, dict) or old not in mapping:
        return False
    value = mapping.pop(old)
    mapping.setdefault(new, value)
    return True


def rename_settings(old: str, new: str) -> None:
    if context.is_offline_mode():
        return
    conn = op.get_bind()
    for row in conn.execute(sa.select(model.c.id, model.c.meta)).all():
        meta = row.meta or {}
        if rename_key(meta.get('builtinTools'), old, new):
            conn.execute(sa.update(model).where(model.c.id == row.id).values(meta=meta))

    defaults = conn.execute(sa.select(config.c.value).where(config.c.key == 'models.default_metadata')).first()
    if defaults and isinstance(defaults.value, dict) and rename_key(defaults.value.get('builtinTools'), old, new):
        conn.execute(sa.update(config).where(config.c.key == 'models.default_metadata').values(value=defaults.value))

    visibility = conn.execute(sa.select(config.c.value).where(config.c.key == 'ui.visibility')).first()
    if visibility and rename_key(visibility.value, f'model_editor.tools.{old}', f'model_editor.tools.{new}'):
        conn.execute(sa.update(config).where(config.c.key == 'ui.visibility').values(value=visibility.value))


def upgrade() -> None:
    columns = {column['name'] for column in sa.inspect(op.get_bind()).get_columns('chat')}
    if 'tasks' in columns and 'todos' not in columns:
        op.alter_column('chat', 'tasks', new_column_name='todos', existing_type=sa.JSON())
    rename_settings('tasks', 'todos')


def downgrade() -> None:
    columns = {column['name'] for column in sa.inspect(op.get_bind()).get_columns('chat')}
    if 'todos' in columns and 'tasks' not in columns:
        op.alter_column('chat', 'todos', new_column_name='tasks', existing_type=sa.JSON())
    rename_settings('todos', 'tasks')
