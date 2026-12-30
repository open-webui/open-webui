from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException, Request, status
from open_webui.config import DATA_DIR, ENABLE_ADMIN_EXPORT
from open_webui.constants import ERROR_MESSAGES
from open_webui.models.config import Config
from open_webui.utils.auth import get_admin_user, get_verified_user
from open_webui.utils.code_interpreter import execute_code_jupyter
from open_webui.utils.misc import get_gravatar_url
from open_webui.utils.secrets import resolve_secret
from pydantic import BaseModel
from starlette.background import BackgroundTask
from starlette.responses import FileResponse

log = logging.getLogger(__name__)

router = APIRouter()


@router.get('/gravatar')
async def get_gravatar(email: str, user=Depends(get_verified_user)):
    return get_gravatar_url(email)


class CodeForm(BaseModel):
    code: str


@router.post('/code/execute')
async def execute_code(request: Request, form_data: CodeForm, user=Depends(get_verified_user)):
    if not await Config.get('code_execution.enable'):
        raise HTTPException(
            status_code=403,
            detail=ERROR_MESSAGES.FEATURE_DISABLED('Code execution'),
        )

    if await Config.get('code_execution.engine') == 'jupyter':
        output = await execute_code_jupyter(
            await Config.get('code_execution.jupyter.url'),
            form_data.code,
            (
                await resolve_secret(await Config.get('code_execution.jupyter.auth_token'))
                if await Config.get('code_execution.jupyter.auth') == 'token'
                else None
            ),
            (
                await resolve_secret(await Config.get('code_execution.jupyter.auth_password'))
                if await Config.get('code_execution.jupyter.auth') == 'password'
                else None
            ),
            await Config.get('code_execution.jupyter.timeout'),
        )

        return output
    else:
        raise HTTPException(
            status_code=400,
            detail=ERROR_MESSAGES.DEFAULT('Code execution engine not supported'),
        )


@router.get('/db/download')
async def download_db(user=Depends(get_admin_user)):
    """Download a snapshot of the SQLite database (admin-only, SQLite deployments only)."""
    if not ENABLE_ADMIN_EXPORT:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)

    # Lazy import avoids circular dependency at module load time
    from open_webui.internal.db import async_engine

    if async_engine.name != 'sqlite':
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.DB_NOT_SQLITE)

    backup_path: Path | None = None
    try:
        fd, raw_path = tempfile.mkstemp(prefix='webui-backup-', suffix='.db')
        backup_path = Path(raw_path)
        os.close(fd)

        # Back up via the pooled connection because closing any fd on the live DB drops POSIX locks.
        async with aiosqlite.connect(backup_path) as backup_conn:
            async with async_engine.connect() as conn:
                raw_conn = await conn.get_raw_connection()
                await raw_conn.driver_connection.backup(backup_conn)
    except BaseException as e:
        if backup_path is not None:
            backup_path.unlink(missing_ok=True)
        if not isinstance(e, Exception):
            raise
        log.exception('Failed to create SQLite database backup')
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail=ERROR_MESSAGES.DEFAULT(e))

    return FileResponse(
        backup_path,
        media_type='application/octet-stream',
        filename='webui.db',
        background=BackgroundTask(backup_path.unlink, missing_ok=True),
    )
