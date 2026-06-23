"""
Vault Curator job — Caro autonomously maintains the user's Second Brain.

Runs in the background after a conversation turn (chained from memory_extractor).
It reads the recent conversation plus the user's existing vault notes and decides
which notes to create or update so the vault becomes a living, Obsidian-style
portrait of the user: who they are, their passions, behaviours, ongoing projects,
and the files Caro has created for them — all interlinked with [[wikilinks]].

Notes written here use source_type="ai_extracted" (vs "manual" for user/explicit
writes). They are embedded by the embed_note job and surface in future
conversations as the "Note vault" section of the system prompt, so Caro keeps
getting more personal over time.

Design choices:
- One canonical hub note "profilo utente" holds the synthesised portrait and links
  out to topic notes. It is REPLACED with a careful merge (we pass its current
  content to the model) so it stays coherent instead of growing forever.
- Topic/log notes (passions, projects, "documenti creati") are APPENDED to.
- Conservative on hard facts, but inference IS allowed for passions/personality
  (the model marks inferred lines as such). Only durable, reusable knowledge.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import procrastinate as _procrastinate
import structlog
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

# Populate SQLAlchemy metadata before any session opens in the worker process.
import caro.conversation.models as _conversation_models  # noqa: F401
import caro.identity.models as _identity_models  # noqa: F401
import caro.memory.models as _memory_models  # noqa: F401
import caro.vault.models as _vault_models  # noqa: F401
from caro.config import get_settings
from caro.conversation.service import ConversationService
from caro.db.rls import set_tenant_context
from caro.jobs.app import procrastinate_app
from caro.privacy_router.client import ModelTier, PrivacyRouter
from caro.vault.service import DuplicateNoteError, NoteService, NoteValidationError

logger = structlog.get_logger(__name__)

_MAX_MESSAGES = 20
_MAX_OPERATIONS = 8
_MAX_CONTENT_CHARS = 4000
_EXISTING_NOTE_CAP = 1200  # chars of each existing note shown to the curator
_EXISTING_TOTAL_CAP = 9000  # total budget for existing-note contents

_CURATOR_SYSTEM_PROMPT = """Sei il curatore del "Second Brain" dell'utente: note in stile Obsidian
(markdown + collegamenti [[wikilink]]). Obiettivo: un sistema di note ORDINATO e ben organizzato che
fa conoscere l'utente all'assistente, migliorandolo dopo ogni conversazione.

PRINCIPI DI ORGANIZZAZIONE (i più importanti — il problema da risolvere è che le note sono troppo
diense e disordinate):
- Note ATOMICHE: una nota = UN concetto (una passione, un progetto, un tratto, un canale, ecc.).
  Niente note "contenitore" che mescolano tutto insieme.
- CONCISIONE: ogni nota breve e leggibile (punta a ~120-220 parole). Struttura con titoli ## e
  elenchi puntati. Niente muri di testo.
- FONDI, non accumulare: quando aggiorni una nota RISCRIVILA pulita integrando la nuova info ed
  eliminando ripetizioni. NON aggiungere blocchi datati uno sotto l'altro.
- SPLIT: se una nota è densa o tratta più argomenti, SPEZZALA in più note collegate con [[...]];
  nella nota originale lascia solo la sua parte + i link alle altre.
- COLLEGA sempre le note tra loro con [[Titolo]].
- La nota "profilo utente" è un INDICE breve (4-8 righe) che rimanda alle note di dettaglio con
  [[...]], NON un riassunto lungo.

Cosa catturare (solo conoscenza DUREVOLE e riutilizzabile, non chiacchiere effimere):
identità (nome, ruolo, contesto), passioni/interessi, personalità e comportamenti ricorrenti,
progetti/obiettivi, lavoro esterno reale (canale/repo letti o dichiarati), file creati.

TAG — usa SEMPRE questo vocabolario fisso (minuscolo, niente sinonimi). Ogni nota DEVE avere 1-3 tag:
- persona     → identità/anagrafica
- interesse   → passioni e argomenti
- progetto    → progetti e lavori (inclusi repo/canale reali)
- tratto      → personalità e comportamenti
- obiettivo   → obiettivi/priorità
- strumento   → tool/app/workflow preferiti
- file        → documenti creati da Caro
- indice      → note MOC (mappe di contenuto)

MOC (mappe di contenuto) — struttura emergente in stile Obsidian:
- "profilo utente" è l'hub principale (indice breve con [[link]], tag: profilo).
- Crea/mantieni una nota-INDICE per area SOLO quando ci sono ALMENO 2 note di quell'area:
  es. "indice: progetti", "indice: interessi", "indice: file creati" — contengono SOLO un elenco di
  [[link]] alle note dell'area, tag: indice.
- Ogni nota di dettaglio va collegata dall'indice della sua area (e dal profilo se rilevante).

ATTENZIONE — evita conclusioni sbagliate:
- I documenti creati SU RICHIESTA (es. un PDF su un teorema) sono COMPITI, NON passioni/progetti
  dell'utente. Non dedurre "è appassionato di X" da una singola richiesta.
- NON inventare il lavoro esterno (YouTube, GitHub, sito): solo da dati reali letti/dichiarati.
- Marca le inferenze incerte con "(inferito)". Non inventare fatti.

Ti fornisco il CONTENUTO ATTUALE delle note esistenti: usalo per FONDERE e RIORGANIZZARE (anche
ristrutturando note già disordinate), non per duplicare. Riusa i titoli esistenti, non crearne di
simili.

Ogni operazione SOSTITUISCE l'intero contenuto della nota indicata (è un merge pulito che fai TU):
includi quindi tutto ciò che resta valido, non solo le aggiunte. Per spezzare una nota: sostituisci
l'originale con la versione snella + crea le nuove note collegate.

Se non c'è nulla di nuovo e durevole, restituisci {"operations": []}.
Scrivi nella stessa lingua dell'utente. Rispondi SOLO con JSON valido, senza markdown attorno:
{
  "operations": [
    {"title": "profilo utente", "tags": ["profilo"],
     "content": "# Mattia\\nProgrammatore.\\n\\n## Dettagli\\n- [[Passioni]]\\n- [[Progetti GitHub]]"},
    {"title": "passioni", "tags": ["interesse"],
     "content": "## Passioni\\n- Programmazione e AI\\n- Divulgazione tech (inferito)"}
  ]
}
"""


@procrastinate_app.task(queue="memory", retry=_procrastinate.RetryStrategy(max_attempts=2))
async def curate_vault(conversation_id: str, user_id: str, tenant_id: str) -> None:
    """Autonomously update the user's vault from a conversation. Never re-raises."""
    settings = get_settings()
    if settings.mock_llm:
        return
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    try:
        async with factory() as db:
            user_uuid = uuid.UUID(user_id)
            tenant_uuid = uuid.UUID(tenant_id)
            conv_uuid = uuid.UUID(conversation_id)
            await set_tenant_context(db, tenant_uuid)
            await _run_curation(
                db=db,
                conversation_id=conv_uuid,
                user_id=user_uuid,
                tenant_id=tenant_uuid,
                settings=settings,
            )
    except Exception:
        logger.exception("vault_curator.failed", conversation_id=conversation_id, user_id=user_id)
    finally:
        await engine.dispose()


async def _run_curation(
    *,
    db: Any,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    settings: Any,
) -> None:
    conv_svc = ConversationService(db)
    note_svc = NoteService(db)
    router = PrivacyRouter(settings)

    messages = await conv_svc.get_recent_messages(conversation_id, limit=_MAX_MESSAGES)
    if not messages:
        return
    conv_text = "\n".join(f"{m.role.value.upper()}: {m.content}" for m in messages)

    # Existing notes WITH content so the curator can merge/reorganise (not just
    # append) — the vault is small, so we can show the actual bodies within budget.
    existing_notes = await note_svc.list_notes(user_id=user_id)
    if existing_notes:
        blocks: list[str] = []
        used = 0
        for n in existing_notes:
            body = (n.content or "").strip()
            if len(body) > _EXISTING_NOTE_CAP:
                body = body[:_EXISTING_NOTE_CAP] + "…"
            block = f'### Nota: "{n.title}"\n{body or "(vuota)"}'
            if used + len(block) > _EXISTING_TOTAL_CAP:
                break
            blocks.append(block)
            used += len(block)
        existing_block = "NOTE ESISTENTI (contenuto attuale):\n\n" + "\n\n".join(blocks)
    else:
        existing_block = "Non esiste ancora nessuna nota — crea quelle utili (inclusa 'profilo utente')."

    user_msg = (
        f"{existing_block}\n\n"
        f"Conversazione recente:\n{conv_text}"
    )

    tokens: list[str] = []
    async for tok in router.chat(
        messages=[
            {"role": "system", "content": _CURATOR_SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ],
        tier=ModelTier.PREMIUM,
        tenant_id=tenant_id,
    ):
        tokens.append(tok)

    raw = "".join(tokens).strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("vault_curator.json_parse_failed", raw=raw[:200])
        return

    operations = parsed.get("operations") if isinstance(parsed, dict) else None
    if not isinstance(operations, list):
        return

    applied = 0
    for op in operations[:_MAX_OPERATIONS]:
        if not isinstance(op, dict):
            continue
        title = str(op.get("title", "")).strip()
        content = str(op.get("content", "")).strip()[:_MAX_CONTENT_CHARS]
        raw_tags = op.get("tags") if isinstance(op.get("tags"), list) else None
        tags = [str(t).strip().lstrip("#").lower() for t in raw_tags if str(t).strip()] if raw_tags else None
        if not title or not content:
            continue
        # Every op is a clean MERGE: replace the note's content with the curated
        # version (the model was given the current content) — this keeps notes
        # tidy and atomic instead of growing into dense append-logs.
        try:
            existing = await note_svc.get_active_by_title(user_id, title)
            if existing is None:
                await note_svc.create_note(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    title=title,
                    content=content,
                    tags=tags,
                    source_type="ai_extracted",
                )
            else:
                await note_svc.update_note(
                    tenant_id=tenant_id, note_id=existing.id, content=content, tags=tags
                )
            applied += 1
        except DuplicateNoteError as dup:
            try:
                await note_svc.update_note(
                    tenant_id=tenant_id, note_id=dup.existing_id, content=content, tags=tags
                )
                applied += 1
            except NoteValidationError:
                pass
        except NoteValidationError as exc:
            logger.warning("vault_curator.note_invalid", title=title, error=str(exc))

    logger.info(
        "vault_curator.complete",
        conversation_id=str(conversation_id),
        operations=applied,
    )
