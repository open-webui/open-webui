"""Keys that may be used once until they expire: the database stand-in for Redis SET NX EX."""

import time

from open_webui.internal.db import Base, get_async_db
from sqlalchemy import BigInteger, Column, Index, Text, delete
from sqlalchemy.exc import IntegrityError


class Nonce(Base):
    __tablename__ = 'nonce'

    id = Column(Text, primary_key=True)  # e.g. "auth:saml:<assertion id>"
    expires_at = Column(BigInteger, nullable=False)  # epoch seconds

    __table_args__ = (Index('ix_nonce_expires_at', 'expires_at'),)


class NoncesTable:
    async def claim(self, key: str, expires_at: int) -> bool:
        """Record a key until it expires; False if it was already claimed."""
        async with get_async_db() as db:
            await db.execute(delete(Nonce).where(Nonce.expires_at <= int(time.time())))
            try:
                db.add(Nonce(id=key, expires_at=expires_at))
                await db.commit()
                return True
            except IntegrityError:
                await db.rollback()
                return False


Nonces = NoncesTable()
