from open_webui.models.access_grants import AccessGrants
from open_webui.models.folders import Folders
from open_webui.utils.access_control.folders import has_folder_access
from sqlalchemy.ext.asyncio import AsyncSession


async def has_artifact_access(user_id: str, artifact, permission: str = 'read', db: AsyncSession | None = None) -> bool:
    """Owner, a direct grant, or the same permission on the artifact's folder."""
    if artifact.user_id == user_id:
        return True
    if await AccessGrants.has_access(
        user_id=user_id, resource_type='artifact', resource_id=artifact.id, permission=permission, db=db
    ):
        return True
    if artifact.folder_id:
        folder = await Folders.get_folder_by_id(artifact.folder_id, db=db)
        return bool(folder) and await has_folder_access(user_id, folder, permission, db)
    return False
