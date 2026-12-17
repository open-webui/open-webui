"""Proof of possession for browser refresh cookies."""

import base64
import hmac
import time
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from fastapi import HTTPException
from open_webui.models.auth_sessions import AuthSessionModel
from open_webui.utils.auth import SESSION_SECRET
from pydantic import BaseModel, ConfigDict, Field


class BrowserProof(BaseModel):
    model_config = ConfigDict(extra='forbid')
    issued_at: int
    signature: str = Field(max_length=88)
    public_key: str | None = Field(default=None, max_length=88)


def verify_browser_binding(
    row: AuthSessionModel, token_id: str, request_id: UUID | None, proof: BrowserProof | None
) -> str | None:
    if 'browser_binding' not in row.data:
        if proof is not None:
            raise HTTPException(401, 'Unexpected browser proof.')
        return None
    if row.data.get('type') != 'browser' or not request_id or not row.refresh_token_id:
        raise HTTPException(401, 'Invalid browser session.')
    binding = row.data['browser_binding']
    now = int(time.time())
    registering = 'session_expires_at' in binding

    # Bind the challenge to both the submitted cookie and the current rotation.
    # A committed rotation invalidates its signature, even for a lost-response retry.
    issued_at = proof.issued_at if proof else now
    if not 0 <= now - issued_at < 60:
        raise HTTPException(401, 'Browser challenge expired.')
    context = f'webui-refresh-v1:{row.id}:{token_id}:{row.refresh_token_id}:{request_id}:{issued_at}'
    challenge = hmac.new(SESSION_SECRET.encode(), context.encode(), 'sha256').hexdigest()
    if not proof:
        raise HTTPException(428, {'challenge': challenge, 'issued_at': issued_at, 'register': registering})

    if registering != (proof.public_key is not None):
        raise HTTPException(401, 'Invalid browser registration.')
    public_key = proof.public_key if registering else binding.get('public_key')
    try:
        if not public_key:
            raise ValueError
        point = base64.b64decode(public_key, validate=True)
        raw = base64.b64decode(proof.signature, validate=True)
        if len(point) != 65 or point[0] != 4 or len(raw) != 64:
            raise ValueError
        key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
        # Web Crypto returns fixed-width r || s, while cryptography expects DER.
        signature = encode_dss_signature(int.from_bytes(raw[:32], 'big'), int.from_bytes(raw[32:], 'big'))
        key.verify(signature, challenge.encode(), ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError):
        raise HTTPException(401, 'Invalid browser proof.') from None
    return public_key
