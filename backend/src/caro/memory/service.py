"""
Memory Service — all DB operations for the Memory subsystem.

Public API used by:
  - orchestrator/graph.py  (retrieve_context node)
  - jobs/memory_extractor.py (after conversation)
  - memory/router.py  (Memory Review API)

All queries run within an RLS-scoped session (tenant_id must be set via
set_tenant_context before calling any method).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from caro.memory.models import Entity, Episode, Fact, PrefSourceType, UserPreference, UserProfile

logger = structlog.get_logger(__name__)

_DEFAULT_K = 5  # default number of episodes to retrieve

# Profile keys used as internal bookkeeping by background jobs (NOT facts about
# the user). Hidden from the "Cosa so di te" view and never injected into the LLM.
_INTERNAL_PROFILE_KEYS = frozenset({"email_monitor_last_check"})

# The flat profile is for a SMALL set of core identity facts only. Everything
# richer (interests, projects, goals, channels…) belongs in the Vault, not here —
# the flat profile is what exploded into duplicate keys.
#
# `_PROFILE_KEY_ALIASES` collapses synonyms onto one canonical key so the LLM
# never invents "github url"/"github link"/"github username" next to
# "github profile", or "job" next to "profession". Applied at BOTH write
# (extractor) and read (injection/email drafting) time, so legacy duplicate keys
# already in the DB are merged on read without a migration.
_PROFILE_KEY_ALIASES: dict[str, str] = {
    "name": "name",
    "user name": "name",
    "user_name": "name",
    "username": "username",  # handle, distinct from real name
    "full name": "name",
    "nome": "name",
    "nickname": "nickname",
    "age": "age",
    "eta": "age",
    "job": "profession",
    "profession": "profession",
    "occupation": "profession",
    "professione": "profession",
    "mestiere": "profession",
    "role": "role",
    "title": "role",
    "job title": "role",
    "company": "company",
    "employer": "company",
    "organization": "company",
    "azienda": "company",
    "location": "location",
    "city": "location",
    "country": "location",
    "citta": "location",
    "timezone": "timezone",
    "tz": "timezone",
    "language": "language",
    "preferred language": "language",
    "lingua": "language",
    "pronouns": "pronouns",
    "email": "email",
    "color": "preferred_color",
    "colour": "preferred_color",
    "favorite color": "preferred_color",
    "favourite color": "preferred_color",
    "preferred color": "preferred_color",
    "interest color": "preferred_color",
    "colore": "preferred_color",
    "colore preferito": "preferred_color",
    "github": "github",
    "github profile": "github",
    "github url": "github",
    "github link": "github",
    "github username": "github",
    "github user": "github",
}

# Canonical keys the flat profile is allowed to hold. Anything not here is a
# rich fact and is dropped from the flat profile (the Vault carries it instead).
_ALLOWED_PROFILE_KEYS = frozenset(_PROFILE_KEY_ALIASES.values())


def canonical_profile_key(key: str) -> str | None:
    """Map a raw profile key onto its canonical form, or None if it is not an
    allowed core-identity key (rich facts belong in the Vault, not the profile)."""
    return _PROFILE_KEY_ALIASES.get(key.strip().lower())

_NOT_FOUND_MARKER = "## Memory context\n\n*No memory data found for this user.*"


# ── Memory lookup result ──────────────────────────────────────────────────────


@dataclass
class MemoryLookupResult:
    """
    Result of a single memory fact lookup.

    Fields
    ------
    found  : True if the fact exists in memory, False if not.
    key    : The profile key that was looked up.
    value  : The stored value (None when found=False).
    source : Where the value came from (e.g. "explicit", "inferred").
             None when found=False.

    Invariant: value is ALWAYS None when found=False.
    The LLM must never receive a "not found" result and invent a value.
    """

    found: bool
    key: str
    value: Any = None
    source: str | None = None


# ── Markdown-aware truncation ─────────────────────────────────────────────────

_VAULT_HEADER = (
    "### Note vault (Second Brain)\n"
    "Note dal Second Brain dell'utente. Distingui la fonte:\n"
    "- Le note SENZA marcatore sono scritte dall'utente → trattale come verità diretta.\n"
    "- Le note marcate «🤖 osservazione di Caro (da confermare)» le hai dedotte tu "
    "automaticamente: sono ipotesi utili ma NON verità certe. Usale con tatto e, se rilevante, "
    "verifica con l'utente invece di darle per assodate.\n"
    "Se una nota contraddice informazioni più recenti della conversazione, chiedi chiarimenti."
)


def smart_truncate_markdown(text: str, max_tokens: int, chars_per_token: int = 4) -> str:
    """
    Truncate markdown at a paragraph (\\n\\n) or header (\\n#) boundary rather
    than mid-character, so we never inject a half-open code block or a broken
    [[link into the system prompt.
    """
    max_chars = max_tokens * chars_per_token
    if len(text) <= max_chars:
        return text
    truncated = text[:max_chars]
    for sep in ("\n#", "\n\n"):
        last = truncated.rfind(sep)
        if last > max_chars // 2:
            return truncated[:last].rstrip() + "…"
    return truncated.rstrip() + "…"


# ── Module-level context formatter ───────────────────────────────────────────


def format_memory_context(
    *,
    profile: dict[str, Any],
    episodes: list[Any],
    preferences: list[Any],
    notes: list[Any] | None = None,
    note_index: list[str] | None = None,
) -> str:
    """
    Assemble a memory context string for injection into the system prompt.

    Vault notes (user-authored truth) get their own labelled section, placed
    BEFORE conversational episodes (AI-inferred observations) so the LLM never
    conflates the two. If ALL inputs are empty, returns an explicit
    "no memory found" marker so the LLM never fills silence with fabrications.
    """
    parts: list[str] = []

    if profile:
        profile_lines = [f"  - {k}: {v}" for k, v in list(profile.items())[:10]]
        parts.append("### User profile\n" + "\n".join(profile_lines))

    if preferences:
        pref_lines: list[str] = []
        for pref, *_ in preferences[:15]:
            pref_lines.append(f"  - [{pref.pref_class}] {pref.pref_key}: {pref.pref_value}")
        if pref_lines:
            parts.append("### Preferenze apprese\n" + "\n".join(pref_lines))

    if note_index:
        # Lightweight table of contents: titles only. Tells the model which notes
        # exist so it never denies having info it wrote down; it can fetch any
        # body on demand via the `note_search` tool.
        index_lines = "\n".join(f"  - [[{t}]]" for t in note_index)
        parts.append(
            "### Indice Vault (titoli delle note esistenti)\n"
            "Queste note esistono nel Second Brain dell'utente. Se una è rilevante ma il suo "
            "contenuto non è qui sotto, recuperalo con lo strumento `note_search` invece di dire "
            "che non sai.\n" + index_lines
        )

    if notes:
        # notes already pre-formatted strings (one per note, markdown-safe)
        note_blocks = [str(n) for n in notes]
        parts.append(_VAULT_HEADER + "\n\n" + "\n\n".join(note_blocks))

    if episodes:
        # episodes already pre-formatted strings or objects with str()
        ep_lines = [str(e) for e in episodes[:8]]
        parts.append("### Past conversation excerpts\n" + "\n".join(ep_lines))

    if not parts:
        return _NOT_FOUND_MARKER

    return "## Memory context\n\n" + "\n\n".join(parts)


class MemoryService:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    # ── Episodes ───────────────────────────────────────────────────────────────

    async def store_episode(
        self,
        *,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
        text: str,
        embedding: list[float] | None = None,
        source_type: str = "conversation",
        source_id: uuid.UUID | None = None,
        metadata: dict[str, Any] | None = None,
        importance_score: float = 0.5,
    ) -> Episode:
        episode = Episode(
            tenant_id=tenant_id,
            user_id=user_id,
            content_text=text,
            content_embedding=embedding,
            source_type=source_type,
            source_id=source_id,
            metadata_=metadata,
            importance_score=importance_score,
        )
        self._db.add(episode)
        await self._db.commit()
        await self._db.refresh(episode)
        logger.debug("memory.episode_stored", episode_id=str(episode.id), chars=len(text))
        return episode

    async def episode_exists_by_source_id(
        self,
        source_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> bool:
        """Return True if an episode with this source_id already exists for the user."""
        result = await self._db.execute(
            select(Episode.id).where(
                Episode.source_id == source_id,
                Episode.user_id == user_id,
            )
        )
        return result.scalar_one_or_none() is not None

    async def retrieve_relevant_episodes(
        self,
        query_embedding: list[float],
        k: int = _DEFAULT_K,
        user_id: uuid.UUID | None = None,
        source_type: str | None = None,
        exclude_source_type: str | None = None,
    ) -> list[Episode]:
        """
        ANN search using pgvector cosine similarity.
        Optionally filter to a specific user and include/exclude a source_type
        (used to separate vault notes from conversational episodes).
        """
        query = select(Episode).where(Episode.content_embedding.isnot(None))
        if user_id is not None:
            query = query.where(Episode.user_id == user_id)
        if source_type is not None:
            query = query.where(Episode.source_type == source_type)
        if exclude_source_type is not None:
            query = query.where(Episode.source_type != exclude_source_type)

        # pgvector cosine distance — <=> operator via text clause
        # Order ascending (lower distance = more similar)
        from sqlalchemy import text as sa_text

        query = query.order_by(
            sa_text("content_embedding <=> CAST(:embedding AS vector)").bindparams(
                embedding=str(query_embedding)
            )
        ).limit(k)

        result = await self._db.execute(query)
        episodes = list(result.scalars().all())
        logger.debug("memory.episodes_retrieved", k=len(episodes))
        return episodes

    async def list_note_titles(
        self,
        user_id: uuid.UUID,
        limit: int = 200,
    ) -> list[str]:
        """Return just the TITLES of a user's vault notes (newest first), for a
        cheap always-on index. The model uses this to know which notes exist, then
        pulls a body on demand with `note_search` — so we inject titles, not whole
        bodies. Returns [] when no titled notes exist."""
        result = await self._db.execute(
            select(Episode.metadata_)
            .where(Episode.user_id == user_id, Episode.source_type == "note")
            .order_by(Episode.created_at.desc())
            .limit(limit)
        )
        titles: list[str] = []
        seen: set[str] = set()
        for (meta,) in result.all():
            if not isinstance(meta, dict):
                continue
            title = str(meta.get("title", "")).strip()
            key = title.lower()
            if title and key not in seen:
                seen.add(key)
                titles.append(title)
        return titles

    @staticmethod
    def format_episodes_for_context(episodes: list[Episode], token_budget: int) -> str:
        """
        Format episodes into a Markdown list, respecting a token budget.

        Episodes are sorted by importance_score descending so high-value ones
        are always included. Each episode is truncated at a sentence boundary
        if it would push the total over budget. Episodes that cannot fit at
        minimum useful length (80 tokens) are dropped.

        Returns an empty string when episodes is empty.
        """
        if not episodes:
            return ""

        min_episode_tokens = 80  # minimum tokens to make an episode useful
        chars_per_token = 4  # conservative estimate used throughout

        sorted_eps = sorted(episodes, key=lambda e: e.importance_score, reverse=True)

        lines: list[str] = []
        tokens_used = 0

        for ep in sorted_eps:
            prefix = "  - "
            prefix_tokens = len(prefix) // chars_per_token
            available_tokens = token_budget - tokens_used - prefix_tokens

            if available_tokens <= 0:
                break  # budget exhausted

            text = ep.content_text
            text_tokens = max(1, len(text) // chars_per_token)

            if text_tokens <= available_tokens:
                # Fits verbatim — always include, even if short
                lines.append(f"{prefix}{text}")
                tokens_used += prefix_tokens + text_tokens
            elif available_tokens < min_episode_tokens:
                # Remaining budget too small to produce a useful truncated excerpt
                break
            else:
                # Truncate at sentence boundary if possible
                max_chars = available_tokens * chars_per_token
                truncated = text[:max_chars]
                for sep in (".", "!", "?", "\n"):
                    last = truncated.rfind(sep)
                    if last > max_chars // 2:
                        truncated = truncated[: last + 1]
                        break
                else:
                    truncated = truncated.rstrip() + "…"

                lines.append(f"{prefix}{truncated}")
                tokens_used = token_budget  # mark as full
                break

        return "\n".join(lines)

    @staticmethod
    def format_notes_for_context(notes: list[Episode], token_budget: int) -> list[str]:
        """
        Format note-episodes into markdown-safe blocks within a token budget.

        Notes are kept in retrieval order (most relevant first). Each note's
        title (from metadata) heads its block; the body is truncated at a
        markdown boundary. Returns a list of blocks (empty if none fit).
        """
        if not notes:
            return []

        chars_per_token = 4
        blocks: list[str] = []
        tokens_used = 0

        for ep in notes:
            available = token_budget - tokens_used
            if available < 40:  # not enough room for a useful note
                break
            title = ""
            is_ai = False
            if ep.metadata_ and isinstance(ep.metadata_, dict):
                title = str(ep.metadata_.get("title", "")).strip()
                is_ai = ep.metadata_.get("note_source_type") == "ai_extracted"
            # content_text is "title\n\ncontent" — drop the duplicated title line
            body = ep.content_text
            if title and body.lower().startswith(title.lower()):
                body = body[len(title):].lstrip("\n")

            body = smart_truncate_markdown(body, max_tokens=available)
            # Tag AI-generated notes so the model treats them as hypotheses, not
            # user-stated truth (the vault header explains the marker).
            marker = " — 🤖 osservazione di Caro (da confermare)" if is_ai else ""
            header = f"**[[{title}]]**{marker}\n" if title else ""
            block = f"{header}{body}".strip()
            blocks.append(block)
            tokens_used += max(1, len(block) // chars_per_token)

        return blocks

    # ── Entities ───────────────────────────────────────────────────────────────

    async def get_or_create_entity(
        self,
        *,
        tenant_id: uuid.UUID,
        name: str,
        entity_type: str,
        properties: dict[str, Any] | None = None,
    ) -> tuple[Entity, bool]:
        """Return (entity, created). Idempotent."""
        result = await self._db.execute(
            select(Entity).where(
                Entity.tenant_id == tenant_id,
                Entity.name == name,
                Entity.entity_type == entity_type,
                Entity.deleted_at.is_(None),
            )
        )
        entity = result.scalar_one_or_none()
        if entity is not None:
            return entity, False

        entity = Entity(
            tenant_id=tenant_id,
            name=name,
            entity_type=entity_type,
            properties=properties or {},
        )
        self._db.add(entity)
        await self._db.flush()
        logger.debug("memory.entity_created", name=name, type=entity_type)
        return entity, True

    async def lookup_entity(
        self,
        name: str,
        entity_type: str | None = None,
    ) -> list[Entity]:
        query = select(Entity).where(
            Entity.name.ilike(f"%{name}%"),
            Entity.deleted_at.is_(None),
        )
        if entity_type is not None:
            query = query.where(Entity.entity_type == entity_type)
        result = await self._db.execute(query.limit(10))
        return list(result.scalars().all())

    # ── Facts ──────────────────────────────────────────────────────────────────

    async def upsert_fact(
        self,
        *,
        tenant_id: uuid.UUID,
        entity_id: uuid.UUID,
        fact_key: str,
        fact_value: Any,
        source_refs: list[dict[str, Any]],
    ) -> Fact:
        """
        Insert a new fact or supersede the existing active one if the value changed.
        If the value is identical, no change is made (idempotent).
        """
        # Find existing active fact with same key
        existing_result = await self._db.execute(
            select(Fact).where(
                Fact.tenant_id == tenant_id,
                Fact.entity_id == entity_id,
                Fact.fact_key == fact_key,
                Fact.superseded_at.is_(None),
                Fact.valid_to.is_(None),
            )
        )
        existing = existing_result.scalar_one_or_none()

        if existing is not None and existing.fact_value == fact_value:
            # Identical value — idempotent, no change
            return existing

        # Create new fact first (needed for superseded_by reference)
        new_fact = Fact(
            tenant_id=tenant_id,
            entity_id=entity_id,
            fact_key=fact_key,
            fact_value=fact_value,
            source_refs=source_refs,
        )
        self._db.add(new_fact)
        await self._db.flush()  # get new_fact.id

        # Supersede the old fact
        if existing is not None:
            now = datetime.now(UTC)
            await self._db.execute(
                update(Fact)
                .where(Fact.id == existing.id)
                .values(superseded_at=now, superseded_by=new_fact.id)
            )

        await self._db.commit()
        await self._db.refresh(new_fact)
        logger.debug(
            "memory.fact_upserted",
            key=fact_key,
            entity_id=str(entity_id),
            superseded=existing is not None,
        )
        return new_fact

    async def get_active_facts(
        self,
        entity_id: uuid.UUID,
    ) -> list[Fact]:
        result = await self._db.execute(
            select(Fact).where(
                Fact.entity_id == entity_id,
                Fact.superseded_at.is_(None),
                Fact.valid_to.is_(None),
            )
        )
        return list(result.scalars().all())

    # ── UserProfile ────────────────────────────────────────────────────────────

    async def get_user_profile(self, user_id: uuid.UUID) -> dict[str, Any]:
        """Return core-identity profile entries as a flat canonical key→value dict.

        Keys are canonicalised (synonyms merged onto one key) and filtered to the
        allowed core-identity set, so legacy duplicate/junk keys already in the DB
        (github url/link/username, job vs profession, the three colour keys…) are
        collapsed on read without a migration. Most-recently-updated row wins on
        collision. Used for LLM injection and email drafting; the raw rows are
        still shown unfiltered in the "Cosa so di te" review UI."""
        result = await self._db.execute(
            select(UserProfile)
            .where(UserProfile.user_id == user_id)
            .order_by(UserProfile.updated_at.asc())
        )
        profiles = result.scalars().all()
        merged: dict[str, Any] = {}
        for p in profiles:
            if p.profile_key in _INTERNAL_PROFILE_KEYS:
                continue
            canon = canonical_profile_key(p.profile_key)
            if canon is None:
                continue
            merged[canon] = p.profile_value  # ascending order → newest wins
        return merged

    async def retrieve_memory_fact(
        self,
        user_id: uuid.UUID,
        key: str,
    ) -> MemoryLookupResult:
        """
        Look up a single fact from the user's profile.

        Returns a MemoryLookupResult with found=True/False.
        NEVER returns None — the caller always gets an explicit signal.
        When found=False, value is always None so the LLM cannot fabricate.
        """
        result = await self._db.execute(
            select(UserProfile).where(
                UserProfile.user_id == user_id,
                UserProfile.profile_key == key,
            )
        )
        rows = result.scalars().all()
        if not rows:
            return MemoryLookupResult(found=False, key=key, value=None, source=None)
        row = rows[0]
        source = None
        if row.confidence_signal and isinstance(row.confidence_signal, dict):
            source = row.confidence_signal.get("source")
        return MemoryLookupResult(found=True, key=key, value=row.profile_value, source=source)

    async def update_user_profile(
        self,
        *,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        profile_key: str,
        profile_value: Any,
        confidence_signal: dict[str, Any],
        source_refs: list[dict[str, Any]],
    ) -> UserProfile:
        """
        Upsert a user profile entry.
        confidence_signal MUST be a dict (Invariante 3), never a number.
        """
        if not isinstance(confidence_signal, dict):
            raise TypeError(
                f"confidence_signal must be a dict, got {type(confidence_signal).__name__}. "
                "Invariante 3: confidence is never a float."
            )

        result = await self._db.execute(
            select(UserProfile).where(
                UserProfile.tenant_id == tenant_id,
                UserProfile.user_id == user_id,
                UserProfile.profile_key == profile_key,
            )
        )
        profile = result.scalar_one_or_none()
        now = datetime.now(UTC)

        if profile is None:
            profile = UserProfile(
                tenant_id=tenant_id,
                user_id=user_id,
                profile_key=profile_key,
                profile_value=profile_value,
                confidence_signal=confidence_signal,
                source_refs=source_refs,
                updated_at=now,
            )
            self._db.add(profile)
        else:
            profile.profile_value = profile_value
            profile.confidence_signal = confidence_signal
            profile.source_refs = source_refs
            profile.updated_at = now

        await self._db.commit()
        await self._db.refresh(profile)
        logger.debug("memory.profile_updated", user_id=str(user_id), key=profile_key)
        return profile

    async def list_facts_for_review(
        self,
        tenant_id: uuid.UUID,
        limit: int = 50,
    ) -> list[Fact]:
        """Return active facts for the Memory Review UI."""
        result = await self._db.execute(
            select(Fact)
            .where(
                Fact.tenant_id == tenant_id,
                Fact.superseded_at.is_(None),
                Fact.valid_to.is_(None),
            )
            .order_by(Fact.valid_from.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def count_user_episodes(self, user_id: uuid.UUID) -> int:
        """Return total episode count for a user (used to trigger synthesis job)."""
        from sqlalchemy import func

        result = await self._db.execute(
            select(func.count()).select_from(Episode).where(Episode.user_id == user_id)
        )
        return result.scalar_one()

    # ── UserPreferences ────────────────────────────────────────────────────────

    async def upsert_preference(
        self,
        *,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        pref_class: str,
        pref_key: str,
        pref_value: Any,
        source_type: str = "inferred",
        evidence_delta: int = 1,
    ) -> UserPreference:
        """
        Insert or update a user preference entry.

        Stability score = base_score(source_type) + 0.05 per additional evidence,
        capped at 1.0. evidence_count accumulates across calls.
        """
        result = await self._db.execute(
            select(UserPreference).where(
                UserPreference.tenant_id == tenant_id,
                UserPreference.user_id == user_id,
                UserPreference.pref_class == pref_class,
                UserPreference.pref_key == pref_key,
            )
        )
        pref = result.scalar_one_or_none()
        now = datetime.now(UTC)

        base_score = PrefSourceType.BASE_SCORES.get(source_type, 0.6)

        if pref is None:
            new_evidence = evidence_delta
            new_score = min(1.0, base_score + 0.05 * (new_evidence - 1))
            pref = UserPreference(
                tenant_id=tenant_id,
                user_id=user_id,
                pref_class=pref_class,
                pref_key=pref_key,
                pref_value=pref_value,
                stability_score=new_score,
                source_type=source_type,
                evidence_count=new_evidence,
                last_confirmed_at=now,
                updated_at=now,
            )
            self._db.add(pref)
        else:
            new_evidence = pref.evidence_count + evidence_delta
            new_score = min(1.0, base_score + 0.05 * (new_evidence - 1))
            pref.pref_value = pref_value
            pref.stability_score = new_score
            pref.source_type = source_type
            pref.evidence_count = new_evidence
            pref.last_confirmed_at = now
            pref.updated_at = now

        await self._db.commit()
        await self._db.refresh(pref)
        logger.debug(
            "memory.preference_upserted",
            user_id=str(user_id),
            pref_class=pref_class,
            key=pref_key,
            stability=pref.stability_score,
        )
        return pref

    @staticmethod
    def _effective_stability(pref: UserPreference) -> float:
        """Apply time decay to stability score. Returns 0.0 for forgotten preferences."""
        if pref.forgotten:
            return 0.0
        if pref.pinned:
            return pref.stability_score
        half_life = PrefSourceType.HALF_LIVES.get(pref.pref_class, 30)
        days_since = (datetime.now(UTC) - pref.last_confirmed_at.replace(tzinfo=UTC)).days
        return pref.stability_score * (0.5 ** (days_since / half_life))

    async def get_preferences_for_context(
        self,
        user_id: uuid.UUID,
        min_stability: float = 0.05,
    ) -> list[tuple[UserPreference, float]]:
        """
        Return active (non-forgotten) preferences with their effective stability
        after time decay, sorted by effective stability descending.
        """
        result = await self._db.execute(
            select(UserPreference).where(
                UserPreference.user_id == user_id,
                UserPreference.forgotten.is_(False),
            )
        )
        prefs = result.scalars().all()
        scored = [
            (p, self._effective_stability(p))
            for p in prefs
            if self._effective_stability(p) >= min_stability
        ]
        return sorted(scored, key=lambda x: x[1], reverse=True)

    async def pin_preference(self, pref_id: uuid.UUID, tenant_id: uuid.UUID) -> UserPreference:
        result = await self._db.execute(
            select(UserPreference).where(
                UserPreference.id == pref_id,
                UserPreference.tenant_id == tenant_id,
            )
        )
        pref = result.scalar_one_or_none()
        if pref is None:
            raise ValueError(f"Preference {pref_id} not found")
        pref.pinned = True
        pref.updated_at = datetime.now(UTC)
        await self._db.commit()
        await self._db.refresh(pref)
        return pref

    async def forget_preference(self, pref_id: uuid.UUID, tenant_id: uuid.UUID) -> UserPreference:
        result = await self._db.execute(
            select(UserPreference).where(
                UserPreference.id == pref_id,
                UserPreference.tenant_id == tenant_id,
            )
        )
        pref = result.scalar_one_or_none()
        if pref is None:
            raise ValueError(f"Preference {pref_id} not found")
        pref.forgotten = True
        pref.updated_at = datetime.now(UTC)
        await self._db.commit()
        await self._db.refresh(pref)
        return pref

    async def correct_preference(
        self,
        pref_id: uuid.UUID,
        tenant_id: uuid.UUID,
        new_value: Any,
    ) -> UserPreference:
        result = await self._db.execute(
            select(UserPreference).where(
                UserPreference.id == pref_id,
                UserPreference.tenant_id == tenant_id,
            )
        )
        pref = result.scalar_one_or_none()
        if pref is None:
            raise ValueError(f"Preference {pref_id} not found")
        now = datetime.now(UTC)
        pref.pref_value = new_value
        pref.source_type = "explicit"
        pref.stability_score = min(
            1.0, PrefSourceType.BASE_SCORES["explicit"] + 0.05 * (pref.evidence_count - 1)
        )
        pref.last_confirmed_at = now
        pref.updated_at = now
        await self._db.commit()
        await self._db.refresh(pref)
        logger.debug("memory.preference_corrected", pref_id=str(pref_id))
        return pref

    async def list_preferences_for_review(
        self,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> list[tuple[UserPreference, float]]:
        """Return all preferences for Memory Review UI, with effective stability."""
        result = await self._db.execute(
            select(UserPreference)
            .where(
                UserPreference.tenant_id == tenant_id,
                UserPreference.user_id == user_id,
            )
            .order_by(UserPreference.pref_class, UserPreference.pref_key)
        )
        prefs = result.scalars().all()
        return [(p, self._effective_stability(p)) for p in prefs]
