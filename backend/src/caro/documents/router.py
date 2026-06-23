"""
Documents REST API.

Lets the user list, download, and delete the documents the agent generated for
them (PowerPoint, Word, PDF, Markdown). Scoped to the authenticated user.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from caro.auth.dependencies import CurrentUser
from caro.db.session import get_db_session
from caro.documents.service import DocumentService

router = APIRouter(prefix="/api/documents", tags=["documents"])


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    filename: str
    mime_type: str
    title: str
    created_at: datetime


def _get_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> DocumentService:
    return DocumentService(db)


@router.get("", response_model=list[DocumentOut])
async def list_documents(
    current_user: CurrentUser,
    svc: Annotated[DocumentService, Depends(_get_service)],
) -> Any:
    """List the authenticated user's documents (newest first)."""
    docs = await svc.list(user_id=current_user.id)
    return [DocumentOut.model_validate(d) for d in docs]


@router.get("/{document_id}/download")
async def download_document(
    document_id: uuid.UUID,
    current_user: CurrentUser,
    svc: Annotated[DocumentService, Depends(_get_service)],
) -> Response:
    """Download a document's raw bytes."""
    doc = await svc.get(user_id=current_user.id, document_id=document_id)
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return Response(
        content=doc.content,
        media_type=doc.mime_type,
        headers={"Content-Disposition": f'attachment; filename="{doc.filename}"'},
    )


@router.delete("/{document_id}", status_code=status.HTTP_200_OK)
async def delete_document(
    document_id: uuid.UUID,
    current_user: CurrentUser,
    svc: Annotated[DocumentService, Depends(_get_service)],
) -> dict:
    """Delete a document."""
    deleted = await svc.delete(user_id=current_user.id, document_id=document_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return {"deleted": True}
