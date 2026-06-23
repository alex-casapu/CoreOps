"""
NoteService — all DB operations for the Second Brain vault.

Responsibilities:
  - CRUD on notes (with lowercase title normalization for case-insensitive links)
  - [[wikilink]] parsing → note_links upsert on every save
  - dangling-link re-resolve on create / rename (in the same transaction)
  - atomic append (SQL concatenation) with a backend-enforced micro-header
  - schedule the embed_note job after writes (Invariante 4: write-through async)

All methods assume the session already has tenant context set
(set_tenant_context) — the router and the job set it before calling.
"""

from __future__ import annotations

import datetime as _dt
import re
import uuid
from dataclasses import dataclass

import structlog
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from caro.vault.models import MAX_NOTE_CONTENT_CHARS, MAX_NOTE_TAGS, Note, NoteLink

logger = structlog.get_logger(__name__)

# Matches [[wikilink]] — captures the inner text, ignores empty brackets.
_WIKILINK_RE = re.compile(r"\[\[([^\[\]]+?)\]\]")


class NoteValidationError(ValueError):
    """Raised when a note fails validation (length, tags, empty title)."""


class DuplicateNoteError(ValueError):
    """Raised when an active note with the same title already exists.

    Carries the existing note's id so callers (e.g. the AI tool) can suggest
    appending instead of failing blindly.
    """

    def __init__(self, existing_id: uuid.UUID, title: str) -> None:
        self.existing_id = existing_id
        self.title = title
        super().__init__(f"Una nota attiva con titolo '{title}' esiste già")


def normalize_title(title: str) -> str:
    """Lowercase + collapse whitespace. Used for both titles and link_text so
    [[Fornitori]] and [[fornitori]] resolve to the same note."""
    return " ".join(title.strip().lower().split())


def parse_wikilinks(content: str) -> list[str]:
    """Return the distinct normalized link targets referenced in *content*,
    preserving first-seen order."""
    seen: dict[str, None] = {}
    for raw in _WIKILINK_RE.findall(content):
        norm = normalize_title(raw)
        if norm and norm not in seen:
            seen[norm] = None
    return list(seen.keys())


@dataclass
class NoteWithLinks:
    """A note plus its resolved/dangling links for the detail view."""

    note: Note
    backlinks: list[NoteLink]
    outgoing_links: list[NoteLink]


class NoteService:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    # ── validation ──────────────────────────────────────────────────────────────

    @staticmethod
    def _validate(content: str, tags: list[str] | None) -> None:
        if content is not None and len(content) > MAX_NOTE_CONTENT_CHARS:
            raise NoteValidationError(
                f"content exceeds {MAX_NOTE_CONTENT_CHARS} characters "
                f"({len(content)}). Split into smaller notes."
            )
        if tags is not None and len(tags) >= MAX_NOTE_TAGS:
            raise NoteValidationError(f"too many tags (max {MAX_NOTE_TAGS - 1})")

    # ── create ──────────────────────────────────────────────────────────────────

    async def create_note(
        self,
        *,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        title: str,
        content: str = "",
        tags: list[str] | None = None,
        source_type: str = "manual",
    ) -> Note:
        norm_title = normalize_title(title)
        if not norm_title:
            raise NoteValidationError("title cannot be empty")
        self._validate(content, tags)

        # Pre-check the duplicate so a unique violation never poisons the
        # transaction (the DB unique index is still the hard guarantee).
        existing = await self._db.execute(
            select(Note.id).where(
                Note.user_id == user_id,
                Note.title == norm_title,
                Note.archived.is_(False),
            )
        )
        dup_id = existing.scalar_one_or_none()
        if dup_id is not None:
            raise DuplicateNoteError(dup_id, norm_title)

        note = Note(
            tenant_id=tenant_id,
            user_id=user_id,
            title=norm_title,
            content=content,
            tags=tags or [],
            source_type=source_type,
        )
        self._db.add(note)
        await self._db.flush()  # need note.id for links + re-resolve

        await self._rebuild_links(note)
        await self._resolve_dangling_to(note)
        await self._db.commit()
        await self._db.refresh(note)

        await self._schedule_embed(note)
        logger.info("vault.note_created", note_id=str(note.id), title=norm_title)
        return note

    # ── update / rename ───────────────────────────────────────────────────────

    async def update_note(
        self,
        *,
        tenant_id: uuid.UUID,
        note_id: uuid.UUID,
        title: str | None = None,
        content: str | None = None,
        tags: list[str] | None = None,
        archived: bool | None = None,
    ) -> Note | None:
        note = await self._get(tenant_id, note_id)
        if note is None:
            return None

        self._validate(content if content is not None else "", tags)

        renamed = False
        if title is not None:
            new_title = normalize_title(title)
            if not new_title:
                raise NoteValidationError("title cannot be empty")
            renamed = new_title != note.title
            note.title = new_title
        if content is not None:
            note.content = content
        if tags is not None:
            note.tags = tags
        if archived is not None:
            note.archived = archived
        note.updated_at = _dt.datetime.now(_dt.UTC)

        await self._db.flush()

        if content is not None:
            await self._rebuild_links(note)
        if renamed and not note.archived:
            # Title changed → previously-dangling links may now match this note.
            await self._resolve_dangling_to(note)

        await self._db.commit()
        await self._db.refresh(note)

        await self._schedule_embed(note)
        logger.info("vault.note_updated", note_id=str(note.id), renamed=renamed)
        return note

    async def append_note(
        self,
        *,
        tenant_id: uuid.UUID,
        note_id: uuid.UUID,
        content: str,
    ) -> Note | None:
        """Atomically append content with a dated micro-header. The header is
        enforced here, not in the LLM prompt, so the note stays readable
        regardless of model behavior."""
        note = await self._get(tenant_id, note_id)
        if note is None:
            return None

        append_text = self._build_append_text(content)
        if len(note.content) + len(append_text) > MAX_NOTE_CONTENT_CHARS:
            raise NoteValidationError(
                f"append would exceed {MAX_NOTE_CONTENT_CHARS} characters"
            )

        # Atomic concatenation — no read-modify-write race with the editor.
        await self._db.execute(
            update(Note)
            .where(Note.id == note_id, Note.tenant_id == tenant_id)
            .values(content=Note.content + append_text, updated_at=_dt.datetime.now(_dt.UTC))
        )
        await self._db.commit()
        await self._db.refresh(note)

        await self._rebuild_links(note)
        await self._db.commit()

        await self._schedule_embed(note)
        logger.info("vault.note_appended", note_id=str(note.id))
        return note

    @staticmethod
    def _build_append_text(content: str) -> str:
        today = _dt.date.today().strftime("%d/%m/%Y")
        return f"\n\n### Aggiornamento del {today}\n\n{content.strip()}"

    # ── delete (soft) ───────────────────────────────────────────────────────────

    async def archive_note(self, *, tenant_id: uuid.UUID, note_id: uuid.UUID) -> bool:
        note = await self._get(tenant_id, note_id)
        if note is None:
            return False
        note.archived = True
        note.updated_at = _dt.datetime.now(_dt.UTC)
        await self._db.commit()
        # Remove its embedded episode so an archived note stops surfacing in context.
        await self._delete_episode_for_note(note_id)
        logger.info("vault.note_archived", note_id=str(note_id))
        return True

    # ── reads ─────────────────────────────────────────────────────────────────

    async def _get(self, tenant_id: uuid.UUID, note_id: uuid.UUID) -> Note | None:
        # Exclude archived (soft-deleted) notes so GET/PATCH/DELETE on a deleted
        # note returns 404 instead of resurrecting it.
        result = await self._db.execute(
            select(Note).where(
                Note.id == note_id,
                Note.tenant_id == tenant_id,
                Note.archived.is_(False),
            )
        )
        return result.scalar_one_or_none()

    async def get_note(self, tenant_id: uuid.UUID, note_id: uuid.UUID) -> Note | None:
        return await self._get(tenant_id, note_id)

    async def get_active_by_title(self, user_id: uuid.UUID, title: str) -> Note | None:
        """Return the active note with this (normalized) title, if any."""
        result = await self._db.execute(
            select(Note).where(
                Note.user_id == user_id,
                Note.title == normalize_title(title),
                Note.archived.is_(False),
            )
        )
        return result.scalar_one_or_none()

    async def list_notes(
        self,
        *,
        user_id: uuid.UUID,
        tag: str | None = None,
        archived: bool = False,
    ) -> list[Note]:
        query = select(Note).where(Note.user_id == user_id, Note.archived == archived)
        if tag:
            query = query.where(Note.tags.contains([tag]))
        query = query.order_by(Note.updated_at.desc())
        result = await self._db.execute(query)
        return list(result.scalars().all())

    async def get_note_with_links(
        self, tenant_id: uuid.UUID, note_id: uuid.UUID
    ) -> NoteWithLinks | None:
        note = await self._get(tenant_id, note_id)
        if note is None:
            return None
        out_result = await self._db.execute(
            select(NoteLink).where(NoteLink.source_note_id == note_id)
        )
        back_result = await self._db.execute(
            select(NoteLink).where(NoteLink.target_note_id == note_id)
        )
        return NoteWithLinks(
            note=note,
            outgoing_links=list(out_result.scalars().all()),
            backlinks=list(back_result.scalars().all()),
        )

    async def autocomplete(
        self, *, user_id: uuid.UUID, prefix: str, limit: int = 10
    ) -> list[Note]:
        norm = normalize_title(prefix)
        query = select(Note).where(Note.user_id == user_id, Note.archived.is_(False))
        if norm:
            query = query.where(Note.title.ilike(f"%{norm}%"))
        query = query.order_by(Note.title).limit(min(limit, 25))
        result = await self._db.execute(query)
        return list(result.scalars().all())

    async def search(self, *, user_id: uuid.UUID, q: str, limit: int = 20) -> list[Note]:
        """Full-text search over title+content (simple config, no stemming)."""
        if not q.strip():
            return []
        stmt = (
            select(Note)
            .where(
                Note.user_id == user_id,
                Note.archived.is_(False),
                text(
                    "to_tsvector('simple', title || ' ' || content) "
                    "@@ plainto_tsquery('simple', :q)"
                ),
            )
            .order_by(Note.updated_at.desc())
            .limit(min(limit, 50))
        )
        result = await self._db.execute(stmt.params(q=q))
        return list(result.scalars().all())

    async def graph(self, *, user_id: uuid.UUID) -> tuple[list[Note], list[NoteLink]]:
        """Return active notes + their resolved edges for the graph view."""
        notes_result = await self._db.execute(
            select(Note).where(Note.user_id == user_id, Note.archived.is_(False))
        )
        notes = list(notes_result.scalars().all())
        active_ids = {n.id for n in notes}
        if not active_ids:
            return notes, []
        links_result = await self._db.execute(
            select(NoteLink).where(
                NoteLink.source_note_id.in_(active_ids),
                NoteLink.target_note_id.isnot(None),
            )
        )
        # Drop edges whose target was archived (still in DB, hidden from the graph).
        edges = [link for link in links_result.scalars().all() if link.target_note_id in active_ids]
        return notes, edges

    async def count_notes(self, *, user_id: uuid.UUID) -> int:
        result = await self._db.execute(
            select(func.count()).select_from(Note).where(Note.user_id == user_id)
        )
        return result.scalar_one()

    # ── link maintenance ────────────────────────────────────────────────────────

    async def _rebuild_links(self, note: Note) -> None:
        """Replace all outgoing links for *note* based on its current content."""
        await self._db.execute(
            delete(NoteLink).where(NoteLink.source_note_id == note.id)
        )
        targets = parse_wikilinks(note.content)
        if not targets:
            return

        # Resolve each target title to an active note (if any) in one query.
        resolved: dict[str, uuid.UUID] = {}
        rows = await self._db.execute(
            select(Note.id, Note.title).where(
                Note.user_id == note.user_id,
                Note.archived.is_(False),
                Note.title.in_(targets),
            )
        )
        for nid, title in rows.all():
            resolved[title] = nid

        for link_text in targets:
            self._db.add(
                NoteLink(
                    tenant_id=note.tenant_id,
                    source_note_id=note.id,
                    target_note_id=resolved.get(link_text),
                    link_text=link_text,
                )
            )

    async def _resolve_dangling_to(self, note: Note) -> None:
        """Point previously-dangling links at *note* now that its title exists.

        Guarded by archived = false so an archived note with the same title can
        never intercept links meant for the new active one.
        """
        if note.archived:
            return
        await self._db.execute(
            update(NoteLink)
            .where(
                NoteLink.tenant_id == note.tenant_id,
                NoteLink.link_text == note.title,
                NoteLink.target_note_id.is_(None),
                NoteLink.source_note_id != note.id,
            )
            .values(target_note_id=note.id)
        )

    # ── episode bridge ──────────────────────────────────────────────────────────

    async def _schedule_embed(self, note: Note) -> None:
        """Schedule the async embed_note job (write-through, non-blocking)."""
        try:
            from caro.jobs.embed_note import embed_note

            await embed_note.defer_async(
                note_id=str(note.id),
                tenant_id=str(note.tenant_id),
                note_updated_at=note.updated_at.isoformat(),
            )
        except Exception:
            # Never let a scheduling hiccup break the user-facing write.
            logger.warning("vault.embed_schedule_failed", note_id=str(note.id))

    async def _delete_episode_for_note(self, note_id: uuid.UUID) -> None:
        from caro.memory.models import Episode

        try:
            await self._db.execute(
                delete(Episode).where(
                    Episode.source_id == note_id, Episode.source_type == "note"
                )
            )
            await self._db.commit()
        except Exception:
            logger.warning("vault.episode_delete_failed", note_id=str(note_id))
