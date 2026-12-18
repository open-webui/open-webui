"""Assertion IDs SAML sign-in has used."""

import time

from open_webui.internal.db import Base, get_async_db
from sqlalchemy import BigInteger, Column, Index, Text, delete
from sqlalchemy.exc import IntegrityError


class SamlAssertion(Base):
    __tablename__ = 'saml_assertion'

    id = Column(Text, primary_key=True)
    expires_at = Column(BigInteger, nullable=False)

    __table_args__ = (Index('ix_saml_assertion_expires', 'expires_at'),)


class SamlAssertionsTable:
    async def mark_used(self, assertion_id: str, expires_at: int) -> bool:
        """False when this assertion was already used."""
        async with get_async_db() as db:
            await db.execute(delete(SamlAssertion).where(SamlAssertion.expires_at <= int(time.time())))
            try:
                db.add(SamlAssertion(id=assertion_id, expires_at=expires_at))
                await db.commit()
                return True
            except IntegrityError:
                await db.rollback()
                return False


SamlAssertions = SamlAssertionsTable()
