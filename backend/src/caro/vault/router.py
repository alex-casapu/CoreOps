"""
Vault API — Second Brain notes, links, graph, search, autocomplete.

  POST   /api/vault/notes                 create a note
  GET    /api/vault/notes                 list notes (filter: tag, archived)
  GET    /api/vault/notes/autocomplete    [[wikilink]] title suggestions
  GET    /api/vault/search                full-text search
  GET    /api/vault/graph                  nodes + edges for the graph view
  GET    /api/vault/notes/{id}            note + backlinks + outgoing links
  PATCH  /api/vault/notes/{id}            update / rename / archive
  DELETE /api/vault/notes/{id}            soft delete (archive)

All endpoints set tenant context (RLS, Invariante 6).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from caro.auth.dependencies import get_current_user
from caro.db.rls import set_tenant_context
from caro.db.session import get_db_session
from caro.identity.models import User
from caro.vault.models import MAX_NOTE_CONTENT_CHARS
from caro.vault.service import DuplicateNoteError, NoteService, NoteValidationError

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/vault", tags=["vault"])


# ── Schemas ───────────────────────────────────────────────────────────────────


class NoteCreateIn(BaseModel):
    title: str
    content: str = Field(default="", max_length=MAX_NOTE_CONTENT_CHARS)
    tags: list[str] = Field(default_factory=list)


class NoteUpdateIn(BaseModel):
    title: str | None = None
    content: str | None = Field(default=None, max_length=MAX_NOTE_CONTENT_CHARS)
    tags: list[str] | None = None
    archived: bool | None = None


class NoteSummaryOut(BaseModel):
    id: uuid.UUID
    title: str
    tags: list[str]
    source_type: str
    archived: bool
    updated_at: datetime


class LinkOut(BaseModel):
    id: uuid.UUID
    source_note_id: uuid.UUID
    target_note_id: uuid.UUID | None
    link_text: str


class NoteOut(BaseModel):
    id: uuid.UUID
    title: str
    content: str
    tags: list[str]
    source_type: str
    archived: bool
    created_at: datetime
    updated_at: datetime


class NoteDetailOut(NoteOut):
    backlinks: list[LinkOut]
    outgoing_links: list[LinkOut]


class AutocompleteOut(BaseModel):
    id: uuid.UUID
    title: str


class GraphNodeOut(BaseModel):
    id: uuid.UUID
    title: str
    tags: list[str]


class GraphEdgeOut(BaseModel):
    source: uuid.UUID
    target: uuid.UUID
    link_text: str


class GraphOut(BaseModel):
    nodes: list[GraphNodeOut]
    edges: list[GraphEdgeOut]


# ── Mappers ───────────────────────────────────────────────────────────────────


def _summary(n: Any) -> NoteSummaryOut:
    return NoteSummaryOut(
        id=n.id,
        title=n.title,
        tags=n.tags,
        source_type=n.source_type,
        archived=n.archived,
        updated_at=n.updated_at,
    )


def _note_out(n: Any) -> NoteOut:
    return NoteOut(
        id=n.id,
        title=n.title,
        content=n.content,
        tags=n.tags,
        source_type=n.source_type,
        archived=n.archived,
        created_at=n.created_at,
        updated_at=n.updated_at,
    )


def _link_out(link: Any) -> LinkOut:
    return LinkOut(
        id=link.id,
        source_note_id=link.source_note_id,
        target_note_id=link.target_note_id,
        link_text=link.link_text,
    )


# ── Endpoints ─────────────────────────────────────────────────────────────────


@router.post("/notes", response_model=NoteOut, status_code=status.HTTP_201_CREATED)
async def create_note(
    body: NoteCreateIn,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> NoteOut:
    await set_tenant_context(db, current_user.tenant_id)
    svc = NoteService(db)
    try:
        note = await svc.create_note(
            tenant_id=current_user.tenant_id,
            user_id=current_user.id,
            title=body.title,
            content=body.content,
            tags=body.tags,
            source_type="manual",
        )
    except DuplicateNoteError as e:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Esiste già una nota con questo titolo."
        ) from e
    except NoteValidationError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
    return _note_out(note)


@router.get("/notes", response_model=list[NoteSummaryOut])
async def list_notes(
    tag: str | None = None,
    archived: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> list[NoteSummaryOut]:
    await set_tenant_context(db, current_user.tenant_id)
    svc = NoteService(db)
    notes = await svc.list_notes(user_id=current_user.id, tag=tag, archived=archived)
    return [_summary(n) for n in notes]


@router.get("/notes/autocomplete", response_model=list[AutocompleteOut])
async def autocomplete(
    q: str = Query(default=""),
    limit: int = Query(default=10, ge=1, le=25),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> list[AutocompleteOut]:
    await set_tenant_context(db, current_user.tenant_id)
    svc = NoteService(db)
    notes = await svc.autocomplete(user_id=current_user.id, prefix=q, limit=limit)
    return [AutocompleteOut(id=n.id, title=n.title) for n in notes]


@router.get("/search", response_model=list[NoteSummaryOut])
async def search_notes(
    q: str = Query(..., min_length=1),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> list[NoteSummaryOut]:
    await set_tenant_context(db, current_user.tenant_id)
    svc = NoteService(db)
    notes = await svc.search(user_id=current_user.id, q=q)
    return [_summary(n) for n in notes]


@router.get("/graph", response_model=GraphOut)
async def graph(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> GraphOut:
    await set_tenant_context(db, current_user.tenant_id)
    svc = NoteService(db)
    notes, edges = await svc.graph(user_id=current_user.id)
    return GraphOut(
        nodes=[GraphNodeOut(id=n.id, title=n.title, tags=n.tags) for n in notes],
        edges=[
            GraphEdgeOut(source=e.source_note_id, target=e.target_note_id, link_text=e.link_text)
            for e in edges
            if e.target_note_id is not None
        ],
    )


@router.get("/notes/{note_id}", response_model=NoteDetailOut)
async def get_note(
    note_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> NoteDetailOut:
    await set_tenant_context(db, current_user.tenant_id)
    svc = NoteService(db)
    detail = await svc.get_note_with_links(current_user.tenant_id, note_id)
    if detail is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Nota non trovata")
    out = _note_out(detail.note)
    return NoteDetailOut(
        **out.model_dump(),
        backlinks=[_link_out(link) for link in detail.backlinks],
        outgoing_links=[_link_out(link) for link in detail.outgoing_links],
    )


@router.patch("/notes/{note_id}", response_model=NoteOut)
async def update_note(
    note_id: uuid.UUID,
    body: NoteUpdateIn,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> NoteOut:
    await set_tenant_context(db, current_user.tenant_id)
    svc = NoteService(db)
    try:
        note = await svc.update_note(
            tenant_id=current_user.tenant_id,
            note_id=note_id,
            title=body.title,
            content=body.content,
            tags=body.tags,
            archived=body.archived,
        )
    except NoteValidationError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
    if note is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Nota non trovata")
    return _note_out(note)


@router.delete("/notes/{note_id}", status_code=status.HTTP_200_OK)
async def delete_note(
    note_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, bool]:
    await set_tenant_context(db, current_user.tenant_id)
    svc = NoteService(db)
    ok = await svc.archive_note(tenant_id=current_user.tenant_id, note_id=note_id)
    if not ok:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Nota non trovata")
    return {"archived": True}
