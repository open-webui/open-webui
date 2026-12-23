import re
from copy import deepcopy

from open_webui.config import DEFAULT_USER_PERMISSIONS
from open_webui.models.config import Config
from open_webui.models.groups import Groups
from open_webui.models.users import UserModel
from open_webui.utils.access_control import fill_missing_permissions, has_permission
from sqlalchemy.ext.asyncio import AsyncSession


async def can_use_channels(user: UserModel, db: AsyncSession | None = None) -> bool:
    config = await Config.get_many('channels.enable', 'user.permissions', db=db)
    if not config.get('channels.enable'):
        return False
    permissions = config.get('user.permissions')
    return user.role == 'admin' or await has_permission(user.id, 'features.channels', permissions, db=db)


async def get_user_ids_with_channels_permission(user_ids: list[str]) -> set[str]:
    """Which of these users have the Channels permission, by default or through a group."""
    defaults = fill_missing_permissions(deepcopy(await Config.get('user.permissions') or {}), DEFAULT_USER_PERMISSIONS)
    if defaults['features']['channels']:
        return set(user_ids)
    groups = await Groups.get_groups_by_member_ids(user_ids, include_inherited=True)
    return {
        user_id
        for user_id, user_groups in groups.items()
        if any((group.permissions or {}).get('features', {}).get('channels') for group in user_groups)
    }


def extract_mentions(message: str, triggerChar: str = '@'):
    # Escape triggerChar in case it's a regex special character
    triggerChar = re.escape(triggerChar)
    pattern = rf'<{triggerChar}([A-Z]):([^<|>]+)(?:\|(?:(?!<{triggerChar})[^>])++)?>'

    matches = re.findall(pattern, message)
    return [{'id_type': id_type, 'id': id_value} for id_type, id_value in matches]


def replace_mentions(message: str, triggerChar: str = '@', use_label: bool = True):
    """
    Replace mentions in the message with either their label (after the pipe `|`)
    or their id if no label exists.

    Example:
      "<@M:gpt-4.1|GPT-4>" -> "GPT-4"   (if use_label=True)
      "<@M:gpt-4.1|GPT-4>" -> "gpt-4.1" (if use_label=False)
    """
    # Escape triggerChar
    triggerChar = re.escape(triggerChar)

    def replacer(match):
        id_type, id_value, label = match.groups()
        return label if use_label and label else id_value

    # Regex captures: idType, id, optional label
    pattern = rf'<{triggerChar}([A-Z]):([^<|>]+)(?:\|((?:(?!<{triggerChar})[^>])++))?>'
    return re.sub(pattern, replacer, message)
