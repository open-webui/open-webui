"""Workspace resolution for resumable machine-agent conversations."""

from collections.abc import Awaitable, Callable
from typing import Any


async def resolve_agent_cwd(
    previous: dict[str, Any] | None,
    metadata: dict[str, Any],
    read_machine_json: Callable[..., Awaitable[Any]],
) -> str | None:
    """Resolve a resumable agent's cwd, recovering from a moved or deleted workspace.

    A saved cwd is retained when the machine confirms it still exists. When it no
    longer exists, the current folder cwd is preferred. The final GET preserves
    the existing behavior for chats with no saved or initial cwd.
    """
    previous_cwd = (previous or {}).get('cwd')
    initial_cwd = metadata.get('initial_machine_cwd')

    if previous_cwd and previous_cwd != initial_cwd:
        checked = await read_machine_json(
            '/files/cwd', method='POST', body={'path': previous_cwd}
        )
        if isinstance(checked, dict) and checked.get('cwd'):
            return checked['cwd']

    if initial_cwd:
        return initial_cwd

    current = await read_machine_json('/files/cwd')
    if isinstance(current, dict) and current.get('cwd'):
        return current['cwd']
    if previous_cwd:
        return previous_cwd
    return None
