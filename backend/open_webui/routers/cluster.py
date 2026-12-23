from fastapi import APIRouter, Depends, HTTPException, Request
from open_webui.utils.auth import get_admin_user
from open_webui.utils.cluster import (
    SYNC_DOMAINS,
    get_cluster_status,
    trigger_cluster_force_sync,
)
from pydantic import BaseModel, Field

router = APIRouter()


class ClusterSyncForm(BaseModel):
    domains: list[str] | None = None
    target_node_id: str | None = None
    wait_timeout_s: float = Field(default=5.0, ge=0.0, le=30.0)


@router.get('/status')
async def cluster_status(request: Request, user=Depends(get_admin_user)):
    """Return discovered cluster nodes, health probes, and per-domain replication status."""
    return await get_cluster_status(request.app)


@router.post('/sync')
async def cluster_force_sync(
    request: Request,
    form_data: ClusterSyncForm,
    user=Depends(get_admin_user),
):
    """Force authoritative cache rehydration and sync across all nodes or a single target node."""
    if form_data.domains:
        invalid = [d for d in form_data.domains if d != 'all' and d not in SYNC_DOMAINS]
        if invalid:
            raise HTTPException(
                status_code=400,
                detail=f'Invalid sync domain(s): {", ".join(invalid)}. Valid domains: {", ".join(SYNC_DOMAINS)}',
            )

    return await trigger_cluster_force_sync(
        request.app,
        domains=form_data.domains,
        target_node_id=form_data.target_node_id,
        wait_timeout_s=form_data.wait_timeout_s,
    )
