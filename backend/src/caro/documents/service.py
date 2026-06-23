"""DocumentService — generate + persist documents, scoped to the user."""

from __future__ import annotations

import uuid
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from caro.documents.generators import generate, raw_artifact
from caro.documents.models import Document

logger = structlog.get_logger(__name__)


class DocumentService:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def create(
        self,
        *,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
        fmt: str,
        title: str,
        sections: list[dict[str, Any]],
    ) -> Document:
        """Generate a file from (title, sections) and store it. Raises ValueError on bad format."""
        data, filename, mime = generate(fmt, title, sections)
        doc = Document(
            tenant_id=tenant_id,
            user_id=user_id,
            filename=filename,
            mime_type=mime,
            title=title,
            content=data,
        )
        self._db.add(doc)
        await self._db.commit()
        await self._db.refresh(doc)
        logger.info("document.created", document_id=str(doc.id), fmt=fmt, bytes=len(data))
        return doc

    async def create_raw(
        self,
        *,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
        filename: str,
        content: str,
        title: str | None = None,
    ) -> Document:
        """Store a raw code/markup file verbatim (e.g. a self-contained .html app)."""
        data, fname, mime = raw_artifact(filename, content)
        doc = Document(
            tenant_id=tenant_id,
            user_id=user_id,
            filename=fname,
            mime_type=mime,
            title=title or fname,
            content=data,
        )
        self._db.add(doc)
        await self._db.commit()
        await self._db.refresh(doc)
        logger.info("document.created_raw", document_id=str(doc.id), filename=fname, bytes=len(data))
        return doc

    async def list(self, *, user_id: uuid.UUID) -> list[Document]:
        result = await self._db.execute(
            select(Document)
            .where(Document.user_id == user_id)
            .order_by(Document.created_at.desc())
        )
        return list(result.scalars().all())

    async def get(self, *, user_id: uuid.UUID, document_id: uuid.UUID) -> Document | None:
        result = await self._db.execute(
            select(Document).where(
                Document.id == document_id,
                Document.user_id == user_id,
            )
        )
        return result.scalar_one_or_none()

    async def delete(self, *, user_id: uuid.UUID, document_id: uuid.UUID) -> bool:
        doc = await self.get(user_id=user_id, document_id=document_id)
        if doc is None:
            return False
        await self._db.delete(doc)
        await self._db.commit()
        return True
