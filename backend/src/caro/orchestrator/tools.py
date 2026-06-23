"""
Tool registry for the ReAct agentic loop.

Defines all tools available to the agent (JSON schema for the LLM +
Python implementations), and provides a ToolExecutor that dispatches
tool calls to the right handler.

Built-in tools:
  email.read_inbox          read recent emails
  email.send                compose + send email (creates PendingAction)
  calendar.read             read upcoming events
  calendar.create_event     create a calendar event (creates PendingAction)
  slack.read_messages       read recent Slack messages
  slack.send_message        send a Slack message (creates PendingAction)
  http_request              make an HTTP request to any URL
  python_exec               execute Python code in a sandboxed subprocess
  skill_save                save working code as a named reusable skill
  skill_list                list the user's saved custom skills
  connector.status          check which integrations are currently active
  memory.note               explicitly save a fact to persistent memory

Custom skills:
  Loaded from the custom_skills DB table at graph build time.
  Each skill is a Python snippet executed via the sandbox.

Invariant: WRITE_EXTERNAL tools MUST create a PendingAction and never
execute the external action directly. Only READ tools may execute
directly and return data to the LLM.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

import structlog

logger = structlog.get_logger(__name__)

# Valid status values — enforced at construction time.
_VALID_STATUSES = frozenset({"ok", "error", "partial"})


# ── Tool result ────────────────────────────────────────────────────────────────


@dataclass
class ToolResult:
    """
    Returned by every tool handler.

    Fields
    ------
    status      : "ok" | "error" | "partial" — machine-readable outcome.
    content     : Text the LLM sees.  For errors this MUST signal failure
                  (e.g. start with "[ERRORE]") so the model cannot infer success.
    error       : Human/machine error description (None when status="ok").
    executed_at : UTC timestamp of when the result was produced.
    action_id   : Set when a PendingAction was created (write-external tools).
    pending_action_id : Alias for action_id — backward compat with graph.py.
    connection_required : Set when a connector OAuth flow must be initiated.
    document    : Set when a document was generated — surfaced as an inline
                  chat card (id, filename, mime_type, title) for download/preview.
    """

    status: Literal["ok", "error", "partial"]
    content: str
    error: str | None = None
    executed_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    action_id: str | None = None
    # Backward-compat aliases kept for graph.py / channel_gateway
    pending_action_id: str | None = None
    connection_required: dict[str, Any] | None = None
    document: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.status not in _VALID_STATUSES:
            raise ValueError(
                f"ToolResult.status must be one of {sorted(_VALID_STATUSES)!r}, got {self.status!r}"
            )
        # Keep action_id / pending_action_id in sync (whichever is set first wins)
        if self.action_id is None and self.pending_action_id is not None:
            self.action_id = self.pending_action_id
        elif self.pending_action_id is None and self.action_id is not None:
            self.pending_action_id = self.action_id


# ── Tool observation formatter ────────────────────────────────────────────────


def format_tool_observation(result: ToolResult) -> str:
    """
    Wrap a ToolResult into a structured observation the LLM will see.

    Format
    ------
    [status: ok|error|partial]
    [error: <description>]          ← only when result.error is set
    <result.content>

    The status header is always the first line so the LLM cannot infer
    success from a tool that returned status="error".  The content follows
    verbatim so the model still has full context (error messages, partial
    data, etc.).
    """
    lines: list[str] = [f"[status: {result.status}]"]
    if result.error:
        lines.append(f"[error: {result.error}]")
    lines.append(result.content)
    return "\n".join(lines)


# ── Tool definitions (JSON schema sent to the LLM) ────────────────────────────


def _fn(name: str, description: str, properties: dict[str, Any], required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
            },
        },
    }


BUILTIN_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    _fn(
        "email_read_inbox",
        "Leggi le email recenti dalla casella di posta. Utile per triage, riassunti, ricerca.",
        {
            "limit": {
                "type": "integer",
                "description": "Numero di email da leggere (default 10, max 30)",
            },
        },
        [],
    ),
    _fn(
        "email_send",
        "Componi e prepara un'email da inviare. Richiede approvazione dell'utente prima dell'invio.",
        {
            "to": {"type": "string", "description": "Indirizzo email destinatario"},
            "subject": {"type": "string", "description": "Oggetto dell'email"},
            "body": {
                "type": "string",
                "description": "Corpo dell'email in formato markdown o testo",
            },
            "thread_id": {"type": "string", "description": "ID thread per le risposte (opzionale)"},
            "attachment_document_ids": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "ID dei documenti generati con create_document da allegare all'email "
                    "(es. il document_id restituito da create_document). Opzionale."
                ),
            },
        },
        ["to", "subject", "body"],
    ),
    _fn(
        "calendar_read",
        "Leggi i prossimi eventi del calendario.",
        {
            "days_ahead": {
                "type": "integer",
                "description": "Quanti giorni in avanti guardare (default 7)",
            },
        },
        [],
    ),
    _fn(
        "calendar_create_event",
        "Crea un evento nel calendario. Richiede approvazione dell'utente.",
        {
            "title": {"type": "string", "description": "Titolo dell'evento"},
            "start": {"type": "string", "description": "Data/ora inizio in formato ISO 8601"},
            "end": {"type": "string", "description": "Data/ora fine in formato ISO 8601"},
            "description": {"type": "string", "description": "Descrizione opzionale"},
            "attendees": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Lista di email dei partecipanti (opzionale)",
            },
            "location": {"type": "string", "description": "Luogo dell'evento (opzionale)"},
        },
        ["title", "start", "end"],
    ),
    _fn(
        "slack_read_messages",
        "Leggi i messaggi recenti su Slack.",
        {
            "channel": {
                "type": "string",
                "description": "Nome canale (es. 'general'). Opzionale — se omesso legge tutto.",
            },
            "limit": {"type": "integer", "description": "Numero di messaggi (default 15, max 50)"},
        },
        [],
    ),
    _fn(
        "slack_send_message",
        "Invia un messaggio su Slack. Richiede approvazione dell'utente.",
        {
            "channel": {"type": "string", "description": "Nome del canale (senza #)"},
            "text": {"type": "string", "description": "Testo del messaggio"},
        },
        ["channel", "text"],
    ),
    _fn(
        "web_search",
        (
            "Cerca sul web informazioni aggiornate: persone, aziende, notizie, ristoranti, "
            "background di un contatto prima di una call, ecc. Restituisce i risultati più "
            "rilevanti con titolo, URL e estratto. Usa questo invece di http_request quando "
            "devi *cercare* qualcosa, non quando conosci già l'URL. "
            "IMPORTANTE: cita SEMPRE le fonti (gli URL dei risultati) nella risposta "
            "all'utente, così può verificarle; non riportare mai fatti senza il link."
        ),
        {
            "query": {"type": "string", "description": "La query di ricerca"},
            "max_results": {
                "type": "integer",
                "description": "Numero di risultati (default 5, max 10)",
            },
        },
        ["query"],
    ),
    _fn(
        "read_webpage",
        (
            "Scarica una pagina web e ne estrae il TESTO LEGGIBILE (senza HTML/JS/menu) per "
            "analizzarla, riassumerla o estrarne informazioni: articoli, siti, pagine Wikipedia, "
            "documentazione. Usa questo quando conosci già l'URL. Se NON hai l'URL o non hai "
            "abbastanza informazioni, usa prima web_search per trovare le fonti e poi read_webpage "
            "per leggerle. Cita sempre l'URL nella risposta."
        ),
        {
            "url": {"type": "string", "description": "URL completo della pagina da leggere"},
            "max_chars": {
                "type": "integer",
                "description": "Massimo numero di caratteri di testo da restituire (default 10000)",
            },
        },
        ["url"],
    ),
    _fn(
        "http_request",
        (
            "Esegui una richiesta HTTP a qualsiasi URL. Usa questo per chiamare API esterne "
            "non ancora integrate nativamente."
        ),
        {
            "url": {"type": "string", "description": "URL completo della richiesta"},
            "method": {
                "type": "string",
                "enum": ["GET", "POST", "PUT", "PATCH", "DELETE"],
                "description": "Metodo HTTP (default GET)",
            },
            "headers": {
                "type": "object",
                "description": "Header HTTP opzionali (es. Authorization)",
            },
            "body": {
                "type": "object",
                "description": "Body JSON per POST/PUT/PATCH (opzionale)",
            },
        },
        ["url"],
    ),
    _fn(
        "python_exec",
        (
            "Esegui codice Python in una sandbox sicura. "
            "Usa questo per qualsiasi operazione non coperta dagli altri tool: "
            "leggere email via IMAP, inviare via SMTP, chiamare API, elaborare dati, ecc. "
            "Variabili d'ambiente disponibili (se il connector è attivo): "
            "GMAIL_TOKEN, SLACK_TOKEN, OUTLOOK_TOKEN (OAuth), "
            "IMAP_HOST, IMAP_PORT, IMAP_USER, IMAP_PASS (IMAP/Zoho/Yahoo/iCloud), "
            "SMTP_HOST, SMTP_PORT (SMTP per invio). "
            "Import disponibili: requests, httpx, json, re, math, datetime, base64, "
            "urllib, csv, hashlib, collections, itertools, pendulum, "
            "imaplib, smtplib, socket, ssl, email, email.mime, email.header."
        ),
        {
            "code": {"type": "string", "description": "Codice Python da eseguire"},
            "timeout": {
                "type": "integer",
                "description": "Timeout in secondi (default 60, max 120)",
            },
        },
        ["code"],
    ),
    _fn(
        "create_document",
        (
            "Crea un documento di TESTO/PROSA completo (presentazione PowerPoint, Word, PDF o nota "
            "Markdown) e lo salva per l'utente, che potrà scaricarlo e visualizzarlo in chat. "
            "Per file di CODICE o pagine web (HTML/CSS/JS/Python…) NON usare questo: usa "
            "`create_code_file`. "
            "Usa il contesto che hai sull'utente (Vault, memoria) per riempire i contenuti senza "
            "chiedere le informazioni di base. "
            "REGOLA FONDAMENTALE: ogni sezione DEVE avere un 'body' con contenuto reale e completo "
            "— più frasi o più righe di testo vero, MAI solo il titolo della sezione né segnaposto. "
            "Scrivi l'intero contenuto del documento DENTRO le sezioni, NON nel messaggio di chat: "
            "nella chat limitati a una riga di conferma, non riscrivere il contenuto. "
            "Punta ad almeno 3-5 sezioni con body sostanzioso (3+ frasi ciascuna) salvo richiesta diversa. "
            "Per le presentazioni (pptx) ogni sezione è una slide e ogni riga del 'body' diventa "
            "un punto elenco."
        ),
        {
            "format": {
                "type": "string",
                "enum": ["pptx", "docx", "pdf", "md"],
                "description": "Formato del documento",
            },
            "title": {"type": "string", "description": "Titolo del documento"},
            "sections": {
                "type": "array",
                "description": "Sezioni del documento (per pptx: una slide per sezione)",
                "items": {
                    "type": "object",
                    "properties": {
                        "heading": {"type": "string", "description": "Titolo della sezione/slide"},
                        "body": {
                            "type": "string",
                            "description": (
                                "Contenuto REALE e completo della sezione (più frasi o più righe). "
                                "Obbligatorio e non vuoto: scrivi qui il testo vero, non solo il "
                                "titolo. Righe separate diventano punti elenco nelle slide."
                            ),
                        },
                    },
                    "required": ["heading", "body"],
                },
            },
        },
        ["format", "title", "sections"],
    ),
    _fn(
        "create_code_file",
        (
            "Crea un FILE DI CODICE o markup completo (HTML, CSS, JS, Python, JSON, SVG…) "
            "e lo salva per l'utente, che potrà scaricarlo e aprirlo (es. un file .html "
            "autonomo da aprire nel browser). USA QUESTO — non create_document — ogni volta "
            "che l'utente chiede un'app, una pagina web, uno script o qualsiasi file di codice. "
            "Scrivi il codice COMPLETO e funzionante nel campo 'content' (per una pagina web "
            "autonoma includi HTML+CSS+JS inline in un solo file .html). Non riscrivere il "
            "codice nella chat: nel messaggio limitati a una riga di conferma."
        ),
        {
            "filename": {
                "type": "string",
                "description": "Nome file con estensione, es. 'calcolatrice.html', 'script.py'",
            },
            "content": {
                "type": "string",
                "description": "Il contenuto COMPLETO del file, salvato così com'è (codice reale, non segnaposto).",
            },
        },
        ["filename", "content"],
    ),
    _fn(
        "list_documents",
        (
            "Elenca i documenti (PDF/Word/PPT/Markdown) realmente creati e salvati per l'utente, "
            "dal più recente. USA SEMPRE questo tool prima di parlare di file esistenti: non "
            "inventare nomi di file, riporta solo quelli restituiti qui."
        ),
        {
            "limit": {
                "type": "integer",
                "description": "Numero massimo di documenti da elencare (default 10).",
            },
        },
        [],
    ),
    _fn(
        "share_document",
        (
            "Mostra un documento già esistente come scheda scaricabile/visualizzabile direttamente "
            "in chat (l'utente potrà aprirlo o scaricarlo). Usalo quando l'utente chiede di avere "
            "in chat un file già creato — NON rigenerare il documento. Identifica il file con "
            "document_id (preferito) oppure con query sul titolo/nome; senza nessuno dei due, "
            "condivide il più recente."
        ),
        {
            "document_id": {
                "type": "string",
                "description": "ID del documento da condividere (preferito, da list_documents).",
            },
            "query": {
                "type": "string",
                "description": "Testo per cercare il documento per titolo/nome se non hai l'id.",
            },
        },
        [],
    ),
    _fn(
        "skill_save",
        (
            "Salva un pezzo di codice Python funzionante come skill permanente con un nome. "
            "Sarà disponibile come tool nelle conversazioni future. "
            "Usa questo dopo aver verificato che il codice funziona con python_exec. "
            "IMPORTANTE: alla chiamata, ogni parametro definito in 'parameters_schema' viene "
            "iniettato come VARIABILE GLOBALE con quel nome. Il codice deve (1) usare "
            "direttamente quelle variabili (NON definire una funzione che non viene mai "
            "chiamata) e (2) fare `print(...)` del risultato finale — solo ciò che viene "
            "stampato su stdout torna all'utente; un semplice `return` viene perso."
        ),
        {
            "skill_name": {
                "type": "string",
                "description": "Nome univoco dello skill (snake_case, es. 'weekly_report')",
            },
            "description": {
                "type": "string",
                "description": "Descrizione chiara di cosa fa lo skill",
            },
            "code": {
                "type": "string",
                "description": (
                    "Il codice Python dello skill. Deve usare le variabili-parametro "
                    "iniettate e stampare il risultato con print(). Esempio per un parametro "
                    "'numero': `print(numero * 2)` — NON `def f(n): return n*2`."
                ),
            },
            "parameters_schema": {
                "type": "object",
                "description": "Schema JSON dei parametri accettati dallo skill (opzionale)",
            },
        },
        ["skill_name", "description", "code"],
    ),
    _fn(
        "skill_list",
        "Elenca gli skill personalizzati salvati dall'utente.",
        {},
        [],
    ),
    _fn(
        "connector_status",
        "Controlla quali integrazioni (Gmail, Calendario, Slack, ecc.) sono attive per l'utente.",
        {},
        [],
    ),
    _fn(
        "memory_note",
        "Salva esplicitamente un fatto importante nella memoria persistente dell'utente.",
        {
            "key": {
                "type": "string",
                "description": "Chiave del fatto (es. 'preferred_meeting_time')",
            },
            "value": {"type": "string", "description": "Valore da ricordare"},
            "importance": {
                "type": "integer",
                "description": "Importanza 1-10 (default 7)",
            },
        },
        ["key", "value"],
    ),
    _fn(
        "note_search",
        (
            "Cerca e LEGGI le note del vault (Second Brain) dell'utente. "
            "Usa questo quando l'indice del Vault mostra una nota che potrebbe contenere "
            "la risposta ma il suo contenuto non è già nel contesto, oppure quando l'utente "
            "chiede qualcosa che potrebbe aver salvato. Cerca per parole chiave del titolo o "
            "del contenuto. Ritorna titolo + contenuto delle note corrispondenti."
        ),
        {
            "query": {
                "type": "string",
                "description": "Parole chiave da cercare (titolo o contenuto), es. 'vortelio' o 'obiettivi'",
            },
        },
        ["query"],
    ),
    _fn(
        "note_create",
        (
            "Crea una nota nel vault (Second Brain) dell'utente. "
            "Usa questo quando l'utente dice 'prendi nota', 'salva nel vault', "
            "'ricordati che...'. Puoi collegare altre note scrivendo [[Titolo Nota]] "
            "nel contenuto."
        ),
        {
            "title": {"type": "string", "description": "Titolo della nota (univoco)"},
            "content": {"type": "string", "description": "Contenuto in markdown"},
            "tags": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Tag opzionali (es. ['lavoro', 'idee'])",
            },
        },
        ["title", "content"],
    ),
    _fn(
        "note_append",
        (
            "Aggiunge contenuto in fondo a una nota esistente del vault senza "
            "sovrascriverla. Preferisci questo a note_update quando devi solo "
            "aggiungere informazioni. Trova prima l'ID con note_create non riuscito "
            "o chiedendo all'utente."
        ),
        {
            "note_id": {"type": "string", "description": "UUID della nota"},
            "content": {"type": "string", "description": "Markdown da aggiungere"},
        },
        ["note_id", "content"],
    ),
    _fn(
        "note_update",
        (
            "Sovrascrive il contenuto di una nota esistente del vault. "
            "Usa solo quando l'utente chiede esplicitamente di riscrivere la nota; "
            "altrimenti usa note_append per non perdere il contenuto esistente."
        ),
        {
            "note_id": {"type": "string", "description": "UUID della nota"},
            "title": {"type": "string", "description": "Nuovo titolo (opzionale, rinomina)"},
            "content": {"type": "string", "description": "Nuovo contenuto completo"},
            "tags": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Nuovi tag (opzionale)",
            },
        },
        ["note_id"],
    ),
    _fn(
        "vault_reorganize",
        (
            "Riorganizza l'INTERO Vault (Second Brain) in stile Obsidian: note atomiche (un "
            "concetto per nota), concise e strutturate, con tag coerenti e note-indice (MOC) per "
            "area, tutte collegate con [[wikilink]]. Usa questo quando l'utente chiede di "
            "riordinare/riorganizzare/ripulire le note o il vault. Le note scritte a mano "
            "dall'utente NON vengono modificate né eliminate, solo collegate."
        ),
        {
            "instructions": {
                "type": "string",
                "description": "Indicazioni opzionali su come riorganizzare (es. 'separa lavoro e hobby')",
            },
        },
        [],
    ),
    _fn(
        "watch_register",
        (
            "Registra un 'watch': un'azione automatica che viene eseguita quando si verifica "
            "una condizione (es. ricevere un'email specifica). "
            "Usa questo quando l'utente dice 'quando X succede, fai Y'."
        ),
        {
            "description": {
                "type": "string",
                "description": "Descrizione leggibile del watch (es. 'Quando Luca risponde, crea evento')",
            },
            "trigger_type": {
                "type": "string",
                "enum": ["email_received", "email_reply", "schedule", "manual"],
                "description": "Tipo di trigger (default: email_received)",
            },
            "trigger_config": {
                "type": "object",
                "description": (
                    "Condizioni del trigger. Per email: "
                    "{from_contains, subject_contains, body_contains} (tutti opzionali)"
                ),
            },
            "action_type": {
                "type": "string",
                "enum": [
                    "notify_user",
                    "create_calendar_event",
                    "send_email",
                    "run_agent_with_context",
                ],
                "description": "Azione da eseguire quando il trigger scatta (default: notify_user)",
            },
            "action_config": {
                "type": "object",
                "description": "Parametri dell'azione (es. titolo evento, destinatario email)",
            },
            "max_triggers": {
                "type": "integer",
                "description": "Quante volte il watch può scattare: 1=una volta, -1=ricorrente (default 1)",
            },
        },
        ["description"],
    ),
    _fn(
        "watch_cancel",
        "Cancella un watch precedentemente registrato.",
        {
            "goal_id": {
                "type": "string",
                "description": "ID del watch da cancellare (UUID)",
            },
        },
        ["goal_id"],
    ),
    _fn(
        "watch_list",
        "Elenca tutti i watch attivi registrati dall'utente.",
        {},
        [],
    ),
]


def _custom_skill_definition(skill_name: str, description: str, parameters_schema: dict) -> dict:
    """Build a tool definition for a user's custom skill."""
    return {
        "type": "function",
        "function": {
            "name": f"skill_{skill_name}",
            "description": f"[Custom skill] {description}",
            "parameters": parameters_schema or {"type": "object", "properties": {}},
        },
    }


async def get_tool_definitions(
    db: Any,
    user_id: uuid.UUID | None,
    tenant_id: uuid.UUID | None,
) -> list[dict[str, Any]]:
    """
    Return all tool definitions for the agent:
    built-in tools + the user's saved custom skills.
    """
    defs = list(BUILTIN_TOOL_DEFINITIONS)

    if db is None or user_id is None:
        return defs

    try:
        from sqlalchemy import select

        from caro.orchestrator.custom_skills import CustomSkill

        result = await db.execute(
            select(CustomSkill)
            .where(CustomSkill.user_id == user_id)
            .order_by(CustomSkill.skill_name)
        )
        skills = result.scalars().all()
        for skill in skills:
            defs.append(
                _custom_skill_definition(
                    skill.skill_name, skill.description, skill.parameters_schema or {}
                )
            )
        if skills:
            logger.debug("tools.custom_skills_loaded", count=len(skills))
    except Exception:
        logger.warning("tools.custom_skills_load_failed")

    return defs


# ── OAuth token refresh helper ────────────────────────────────────────────────

_TOKEN_REFRESH_BUFFER_SECONDS = 300  # refresh if token expires within 5 minutes


async def _refresh_oauth_token_if_needed(
    connector: Any,
    token_data: dict[str, Any],
    db: Any,
) -> str | None:
    """Return a valid access_token for an OAuth connector.

    If the stored token is expired (or will expire within the buffer window),
    use the refresh_token to obtain a new one and persist it to the DB.
    Falls back to the stored token on any refresh error.
    """
    import datetime as _dt

    from caro.config import get_settings as _get_settings

    access_token = token_data.get("access_token", "")
    refresh_token = token_data.get("refresh_token", "")
    expires_at_str = token_data.get("expires_at")

    # Decide whether a refresh is needed. When we CANNOT prove the token is still
    # valid (missing or unparseable expires_at) but we hold a refresh_token, we
    # refresh proactively rather than risk a 401. Without this, connectors whose
    # stored token has no expires_at (e.g. the Calendar/httpx path) never refresh
    # and start failing with 401 once the access token silently expires — unlike
    # the Gmail path, which auto-refreshes via google.oauth2 Credentials.
    needs_refresh = False
    if not access_token:
        needs_refresh = True
    elif expires_at_str:
        try:
            exp = _dt.datetime.fromisoformat(expires_at_str)
            # Make naive datetimes UTC-aware for comparison
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=_dt.UTC)
            now = _dt.datetime.now(_dt.UTC)
            needs_refresh = (exp - now).total_seconds() < _TOKEN_REFRESH_BUFFER_SECONDS
        except ValueError:
            needs_refresh = True  # unparseable expires_at — can't verify, refresh
    else:
        needs_refresh = True  # no expiry info — can't verify, refresh to be safe

    if not needs_refresh or not refresh_token:
        return access_token or None

    # Determine the correct token endpoint and credentials for this provider
    settings = _get_settings()
    provider = str(connector.provider)

    try:
        import httpx as _httpx

        if provider in ("google", "gmail", "gcal"):
            token_url = "https://oauth2.googleapis.com/token"
            post_data = {
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            }
        elif provider == "outlook":
            tenant = token_data.get("tenant_id", "common")
            token_url = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
            post_data = {
                "client_id": settings.microsoft_client_id,
                "client_secret": settings.microsoft_client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
                "scope": "offline_access https://graph.microsoft.com/.default",
            }
        else:
            # Provider doesn't use standard refresh (e.g. Slack tokens don't expire)
            return access_token or None

        async with _httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(token_url, data=post_data)

        if resp.status_code == 200:
            new_data = resp.json()
            new_access = new_data.get("access_token", "")
            expires_in = int(new_data.get("expires_in", 3600))
            new_exp = (_dt.datetime.now(_dt.UTC) + _dt.timedelta(seconds=expires_in)).isoformat()
            updated = {
                **token_data,
                "access_token": new_access,
                "expires_at": new_exp,
            }
            if "refresh_token" in new_data:
                updated["refresh_token"] = new_data["refresh_token"]

            from mcp_servers.gmail.oauth import encrypt_token  # type: ignore[import-not-found]

            connector.oauth_token_encrypted = encrypt_token(updated)
            await db.commit()
            logger.info(
                "token.refreshed",
                provider=provider,
                connector_id=str(connector.id),
                new_expires_at=new_exp,
            )
            return new_access
        else:
            logger.warning(
                "token.refresh_failed",
                provider=provider,
                status=resp.status_code,
                error=resp.text[:200],
            )
            return access_token or None

    except Exception:
        logger.warning("token.refresh_error", provider=provider, exc_info=True)
        return access_token or None


# ── Tool executor ──────────────────────────────────────────────────────────────


class ToolExecutor:
    """
    Dispatches ToolCall objects to the correct handler.

    Each handler returns a ToolResult with:
      - content: formatted text the LLM sees
      - pending_action_id: set when a PendingAction was created
      - connection_required: set when a connector is missing
    """

    def __init__(
        self,
        *,
        db: Any,
        privacy_router: Any,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
    ) -> None:
        self._db = db
        self._pr = privacy_router
        self._user_id = user_id
        self._tenant_id = tenant_id

    async def execute(self, tool_call: Any) -> ToolResult:  # tool_call: ToolCall
        """Dispatch a single tool call to its handler."""
        name = tool_call.name
        args = tool_call.arguments

        logger.info("tool.execute", name=name, args=str(args)[:120])

        dispatch = {
            "email_read_inbox": self._email_read,
            "email_send": self._email_send,
            "calendar_read": self._calendar_read,
            "calendar_create_event": self._calendar_create,
            "slack_read_messages": self._slack_read,
            "slack_send_message": self._slack_send,
            "web_search": self._web_search,
            "read_webpage": self._read_webpage,
            "http_request": self._http_request,
            "python_exec": self._python_exec,
            "create_document": self._create_document,
            "create_code_file": self._create_code_file,
            "list_documents": self._list_documents,
            "share_document": self._share_document,
            "skill_save": self._skill_save,
            "skill_list": self._skill_list,
            "connector_status": self._connector_status,
            "memory_note": self._memory_note,
            "note_search": self._note_search,
            "note_create": self._note_create,
            "note_append": self._note_append,
            "note_update": self._note_update,
            "vault_reorganize": self._vault_reorganize,
            "watch_register": self._watch_register,
            "watch_cancel": self._watch_cancel,
            "watch_list": self._watch_list,
        }

        handler = dispatch.get(name)
        if handler:
            try:
                result = await handler(args)
                # Handlers written before Task-1 may return bare ToolResult without status.
                # Promote them here so callers always see a valid status.
                if not hasattr(result, "status") or result.status not in _VALID_STATUSES:
                    result = ToolResult(
                        status="ok",
                        content=result.content,
                        pending_action_id=result.pending_action_id,
                        connection_required=result.connection_required,
                        document=result.document,
                    )
                return result
            except BaseException as exc:
                logger.exception("tool.handler_failed", name=name)
                return ToolResult(
                    status="error",
                    content=f"[ERRORE] Tool '{name}' non eseguito: {exc}",
                    error=f"{type(exc).__name__}: {exc}",
                )

        # Custom skill (skill_*)
        if name.startswith("skill_"):
            skill_name = name[len("skill_") :]
            try:
                return await self._run_custom_skill(skill_name, args)
            except BaseException as exc:
                logger.exception("tool.custom_skill_failed", name=name)
                return ToolResult(
                    status="error",
                    content=f"[ERRORE] Skill '{name}' non eseguita: {exc}",
                    error=f"{type(exc).__name__}: {exc}",
                )

        # Composio tool
        try:
            return await self._composio_action(name, args)
        except BaseException as exc:
            logger.exception("tool.composio_failed", name=name)
            return ToolResult(
                status="error",
                content=f"[ERRORE] Tool Composio '{name}' non eseguito: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

    # ── Connector check helper ─────────────────────────────────────────────────

    async def _assert_connector(self, category: str) -> None:
        """Raises ConnectorMissingError if no active connector for category."""
        from caro.orchestrator.graph import _assert_has_connector

        await _assert_has_connector(self._db, self._user_id, self._tenant_id, category)

    # ── Email tools ───────────────────────────────────────────────────────────

    async def _email_read(self, args: dict) -> ToolResult:
        from caro.tool_runner.errors import ConnectorMissingError

        try:
            await self._assert_connector("email")
        except ConnectorMissingError as e:
            return ToolResult(
                status="error",
                content="[ERRORE] Nessun connector email attivo.",
                error="connection_required",
                connection_required={"category": e.category, "providers": e.providers},
            )

        try:
            from caro.mcp_clients.gmail_client import register_gmail_tools
            from caro.mcp_clients.imap_client import register_imap_tools
            from caro.mcp_clients.outlook_client import register_outlook_tools
            from caro.skills.email_triage import email_triage_skill
            from caro.tool_runner.runner import UserContext, get_tool_runner

            runner = get_tool_runner()
            register_gmail_tools(runner, self._db)
            register_outlook_tools(runner, self._db)
            register_imap_tools(runner, self._db)

            ctx = UserContext(user_id=self._user_id, tenant_id=self._tenant_id)
            emails = await email_triage_skill(
                user_context=ctx,
                runner=runner,
                privacy_router=self._pr,
                db=self._db,
            )
            if not emails:
                return ToolResult(status="ok", content="Nessuna email importante trovata.")
            lines = [
                f"- [{e.priority.upper()}] {e.from_} — {e.subject}: {e.summary}" for e in emails
            ]
            return ToolResult(status="ok", content="## Email recenti\n" + "\n".join(lines))
        except Exception as exc:
            return ToolResult(
                status="error",
                content=f"[ERRORE] Lettura email non riuscita: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

    async def _email_send(self, args: dict) -> ToolResult:
        from caro.tool_runner.errors import ConnectorMissingError

        try:
            await self._assert_connector("email")
        except ConnectorMissingError as e:
            return ToolResult(
                status="error",
                content="[ERRORE] Nessun connector email attivo.",
                error="connection_required",
                connection_required={"category": e.category, "providers": e.providers},
            )

        try:
            import uuid as _uuid

            from sqlalchemy import select

            from caro.action_gate.models import PendingAction
            from caro.identity.models import Connector, ConnectorStatus

            # Determine which email connector is active so action_gate can look up
            # the correct ToolRunner tool by name (e.g. "gmail.send_email").
            provider_to_tool: dict[str, str] = {
                "google": "gmail.send_email",
                "gmail": "gmail.send_email",
                "imap": "imap.send_email",
                "outlook": "outlook.send_email",
            }
            email_providers = list(provider_to_tool.keys())
            conn_result = await self._db.execute(
                select(Connector)
                .where(
                    Connector.user_id == self._user_id,
                    Connector.tenant_id == self._tenant_id,
                    Connector.provider.in_(email_providers),
                    Connector.status == ConnectorStatus.active,
                )
                .limit(1)
            )
            active_conn = conn_result.scalar_one_or_none()
            action_type = (
                provider_to_tool.get(active_conn.provider, "gmail.send_email")
                if active_conn
                else "gmail.send_email"
            )

            # Normalize attachment ids. Models pass these in every shape: a real
            # list, a single string, a JSON string, even a Python-repr list
            # ("['<uuid>']"). Extract UUIDs by regex from the stringified value so
            # all forms work and we never store a malformed id.
            import re as _re

            _UUID_RE = _re.compile(
                r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
            )
            raw_att = args.get("attachment_document_ids")
            attachment_ids = _UUID_RE.findall(str(raw_att)) if raw_att else []

            body_text = str(args.get("body", ""))
            body_lower = body_text.lower()

            # Guardrail 1: never let template placeholders reach the user.
            if _re.search(r"\[(il tuo nome|tuo nome|nome|data|azienda|firma)\]", body_lower):
                return ToolResult(
                    status="error",
                    content=(
                        "[ERRORE] Il corpo contiene un segnaposto (es. [Il tuo nome]). "
                        "Riscrivi l'email SENZA segnaposto: firma col nome reale dell'utente se "
                        "lo conosci dalla memoria, altrimenti usa una chiusura neutra senza nome."
                    ),
                    error="placeholder_in_body",
                )

            # Guardrail 2: if the body claims an attachment, an attachment must exist.
            claims_attachment = any(
                kw in body_lower
                for kw in ("in allegato", "ti allego", "allego ", "allegato", "attached", "in allegata")
            )
            if claims_attachment and not attachment_ids:
                return ToolResult(
                    status="error",
                    content=(
                        "[ERRORE] Il corpo dice che c'è un allegato ma non hai allegato nulla. "
                        "Trova l'id del documento con list_documents e richiama email_send con "
                        "attachment_document_ids, oppure togli la frase sull'allegato."
                    ),
                    error="missing_attachment",
                )

            pa = PendingAction(
                id=_uuid.uuid4(),
                tenant_id=self._tenant_id,
                user_id=self._user_id,
                action_type=action_type,
                payload={
                    "to": args.get("to", ""),
                    "subject": args.get("subject", ""),
                    "body": args.get("body", ""),
                    "thread_id": args.get("thread_id"),
                    "attachment_document_ids": attachment_ids,
                },
                risk_level="write_external",
            )
            self._db.add(pa)
            await self._db.flush()
            await self._db.commit()
            await self._db.refresh(pa)

            att_line = f"\n**Allegati**: {len(attachment_ids)} documento/i" if attachment_ids else ""
            return ToolResult(
                status="partial",
                content=(
                    f"[IN ATTESA DI APPROVAZIONE] La bozza è stata creata ma NON inviata.\n"
                    f"**A**: {args.get('to')}\n"
                    f"**Oggetto**: {args.get('subject')}{att_line}\n"
                    f"**Corpo**:\n{args.get('body', '')[:500]}"
                ),
                pending_action_id=str(pa.id),
            )
        except Exception as exc:
            logger.exception("tool.email_send_failed")
            return ToolResult(
                status="error",
                content=f"[ERRORE] Preparazione email non riuscita: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

    # ── Calendar tools ────────────────────────────────────────────────────────

    async def _calendar_read(self, args: dict) -> ToolResult:
        from caro.tool_runner.errors import ConnectorMissingError

        try:
            await self._assert_connector("calendar")
        except ConnectorMissingError as e:
            return ToolResult(
                status="error",
                content="[ERRORE] Nessun connector calendario attivo.",
                error="connection_required",
                connection_required={"category": e.category, "providers": e.providers},
            )

        try:
            from caro.mcp_clients.gcal_client import register_gcal_tools
            from caro.skills.calendar_view import calendar_view_skill
            from caro.tool_runner.runner import UserContext, get_tool_runner

            runner = get_tool_runner()
            register_gcal_tools(runner, self._db)

            ctx = UserContext(user_id=self._user_id, tenant_id=self._tenant_id)
            days = int(args.get("days_ahead", 7))
            events = await calendar_view_skill(
                user_context=ctx, runner=runner, db=self._db, days_ahead=days
            )
            if not events:
                return ToolResult(status="ok", content=f"Nessun evento nei prossimi {days} giorni.")
            lines = []
            for e in events:
                start = e.start[:16].replace("T", " ") if e.start else "?"
                atts = f" — con {', '.join(e.attendees)}" if e.attendees else ""
                loc = f" @ {e.location}" if e.location else ""
                lines.append(f"- **{e.title}** {start}{loc}{atts}")
            return ToolResult(
                status="ok", content=f"## Prossimi {days} giorni\n" + "\n".join(lines)
            )
        except Exception as exc:
            return ToolResult(
                status="error",
                content=f"[ERRORE] Lettura calendario non riuscita: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

    async def _calendar_create(self, args: dict) -> ToolResult:
        from caro.tool_runner.errors import ConnectorMissingError

        try:
            await self._assert_connector("calendar")
        except ConnectorMissingError as e:
            return ToolResult(
                status="error",
                content="[ERRORE] Nessun connector calendario attivo.",
                error="connection_required",
                connection_required={"category": e.category, "providers": e.providers},
            )

        try:
            import uuid as _uuid

            from caro.action_gate.models import PendingAction

            pa = PendingAction(
                id=_uuid.uuid4(),
                tenant_id=self._tenant_id,
                user_id=self._user_id,
                action_type="gcal.create_event",
                payload={
                    "title": args.get("title", ""),
                    "start": args.get("start", ""),
                    "end": args.get("end", ""),
                    "description": args.get("description", ""),
                    "attendees": args.get("attendees", []),
                    "location": args.get("location", ""),
                },
                risk_level="write_external",
            )
            self._db.add(pa)
            await self._db.flush()
            await self._db.commit()
            await self._db.refresh(pa)

            atts = ", ".join(args.get("attendees", [])) or "nessuno"
            return ToolResult(
                status="partial",
                content=(
                    f"[IN ATTESA DI APPROVAZIONE] La bozza è stata creata ma NON aggiunta al calendario.\n"
                    f"**Titolo**: {args.get('title')}\n"
                    f"**Inizio**: {args.get('start')}\n"
                    f"**Fine**: {args.get('end')}\n"
                    f"**Partecipanti**: {atts}"
                ),
                pending_action_id=str(pa.id),
            )
        except Exception as exc:
            logger.exception("tool.calendar_create_failed")
            return ToolResult(
                status="error",
                content=f"[ERRORE] Creazione evento non riuscita: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

    # ── Slack tools ───────────────────────────────────────────────────────────

    async def _slack_read(self, args: dict) -> ToolResult:
        from caro.tool_runner.errors import ConnectorMissingError

        try:
            await self._assert_connector("messaging")
        except ConnectorMissingError as e:
            return ToolResult(
                status="error",
                content="[ERRORE] Nessun connector Slack attivo.",
                error="connection_required",
                connection_required={"category": e.category, "providers": e.providers},
            )

        try:
            from caro.mcp_clients.slack_client import register_slack_tools
            from caro.tool_runner.runner import UserContext, get_tool_runner

            runner = get_tool_runner()
            register_slack_tools(runner, self._db)
            ctx = UserContext(user_id=self._user_id, tenant_id=self._tenant_id)

            limit = min(int(args.get("limit", 15)), 50)
            params: dict[str, Any] = {"limit": limit}
            if channel := args.get("channel"):
                params["channel"] = channel

            msgs = await runner.execute(
                "slack.get_messages", params=params, user_context=ctx, db=self._db
            )
            if not msgs:
                return ToolResult(status="ok", content="Nessun messaggio trovato su Slack.")
            lines = [
                f"- **#{m.get('channel_id', '?')}** `{m.get('user', '?')}`: {m.get('text', '')}"
                for m in msgs[:limit]
            ]
            return ToolResult(status="ok", content="## Messaggi Slack\n" + "\n".join(lines))
        except Exception as exc:
            return ToolResult(
                status="error",
                content=f"[ERRORE] Lettura Slack non riuscita: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

    async def _slack_send(self, args: dict) -> ToolResult:
        from caro.tool_runner.errors import ConnectorMissingError

        try:
            await self._assert_connector("messaging")
        except ConnectorMissingError as e:
            return ToolResult(
                status="error",
                content="[ERRORE] Nessun connector Slack attivo.",
                error="connection_required",
                connection_required={"category": e.category, "providers": e.providers},
            )

        try:
            from caro.mcp_clients.slack_client import register_slack_tools
            from caro.tool_runner.runner import UserContext, get_tool_runner

            runner = get_tool_runner()
            register_slack_tools(runner, self._db)
            ctx = UserContext(user_id=self._user_id, tenant_id=self._tenant_id)

            channel = args.get("channel", "general")
            text = args.get("text", "")

            action = await runner.execute(
                "slack.send_message",
                params={"channel": channel, "text": text},
                user_context=ctx,
                db=self._db,
            )
            return ToolResult(
                status="partial",
                content=(
                    f"[IN ATTESA DI APPROVAZIONE] Il messaggio è stato creato ma NON inviato.\n"
                    f"**Canale**: #{channel}\n"
                    f"**Testo**: {text}"
                ),
                pending_action_id=str(action.id),
            )
        except Exception as exc:
            logger.exception("tool.slack_send_failed")
            return ToolResult(
                status="error",
                content=f"[ERRORE] Preparazione messaggio Slack non riuscita: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

    # ── Web search ────────────────────────────────────────────────────────────

    async def _web_search(self, args: dict) -> ToolResult:
        from caro.web_search import web_search

        query = str(args.get("query", "")).strip()
        if not query:
            return ToolResult(
                status="error",
                content="[ERRORE] Query di ricerca vuota.",
                error="validation_error",
            )
        max_results = int(args.get("max_results", 5) or 5)

        try:
            res = await web_search(query, max_results=max_results)
        except Exception as exc:
            return ToolResult(
                status="error",
                content=f"[ERRORE] Ricerca web non riuscita: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

        results = res.get("results", [])
        if not results and not res.get("answer"):
            return ToolResult(
                status="ok",
                content=f"Nessun risultato per «{query}».",
            )

        parts: list[str] = []
        if res.get("answer"):
            parts.append(f"**Risposta sintetica:** {res['answer']}")
        for i, r in enumerate(results, 1):
            parts.append(
                f"{i}. **{r['title']}**\n   {r['url']}\n   {r['snippet'][:300]}"
            )
        return ToolResult(status="ok", content="\n\n".join(parts))

    async def _read_webpage(self, args: dict) -> ToolResult:
        import re as _re

        import httpx

        url = str(args.get("url", "")).strip()
        if not url:
            return ToolResult(
                status="error", content="[ERRORE] URL mancante.", error="validation_error"
            )
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        try:
            max_chars = int(args.get("max_chars", 10000) or 10000)
        except (TypeError, ValueError):
            max_chars = 10000
        max_chars = max(500, min(max_chars, 40000))

        # Site-specific readers: generic HTML extraction is useless on JS-rendered
        # YouTube and weak on GitHub. Use their real data sources instead.
        import urllib.parse as _urlparse

        host = _urlparse.urlparse(url).netloc.lower()
        if "youtube.com" in host or "youtu.be" in host:
            return await self._read_youtube(url)
        if host == "github.com" or host.endswith(".github.com"):
            return await self._read_github(url, max_chars)

        try:
            async with httpx.AsyncClient(
                timeout=25.0,
                follow_redirects=True,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
                    )
                },
            ) as client:
                resp = await client.get(url)
                resp.raise_for_status()
        except Exception as exc:
            return ToolResult(
                status="error",
                content=f"[ERRORE] Impossibile scaricare la pagina: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

        ctype = resp.headers.get("content-type", "")
        raw = resp.text

        # Non-HTML (JSON, plain text, etc.) → return as-is, truncated.
        if "html" not in ctype.lower():
            body = raw.strip()
            truncated = len(body) > max_chars
            return ToolResult(
                status="ok",
                content=(
                    f"Fonte: {url}\n\n{body[:max_chars]}"
                    + ("\n\n…[contenuto troncato]" if truncated else "")
                ),
            )

        # HTML → extract readable text with lxml (strip script/style/nav/etc.).
        try:
            import lxml.html as _lh

            doc = _lh.fromstring(raw)
            title = (doc.findtext(".//title") or "").strip()
            for el in doc.xpath(
                "//script|//style|//noscript|//svg|//nav|//header|//footer|//form|//aside"
            ):
                el.drop_tree()
            root = doc.body if doc.body is not None else doc
            # text_content() joins block elements with no separator ("TitoloPrimo…").
            # Append a newline after each block-level element so paragraphs stay split.
            _block = {
                "p", "div", "br", "li", "ul", "ol", "tr", "section", "article",
                "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre",
            }
            for el in root.iter():
                if el.tag in _block:
                    el.tail = (el.tail or "") + "\n"
            text = root.text_content()
        except Exception:
            # Fallback: crude tag strip.
            title = ""
            text = _re.sub(r"<[^>]+>", " ", raw)

        # Collapse whitespace into readable paragraphs.
        lines = [ln.strip() for ln in text.splitlines()]
        text = "\n".join(ln for ln in lines if ln)
        text = _re.sub(r"\n{3,}", "\n\n", text).strip()

        if not text:
            return ToolResult(
                status="ok",
                content=f"Fonte: {url}\n\n(La pagina non contiene testo leggibile estraibile.)",
            )

        truncated = len(text) > max_chars
        header = f"Fonte: {url}" + (f"\nTitolo: {title}" if title else "")
        return ToolResult(
            status="ok",
            content=(
                f"{header}\n\n{text[:max_chars]}"
                + ("\n\n…[contenuto troncato — chiedi se vuoi il resto]" if truncated else "")
            ),
        )

    async def _read_youtube(self, url: str) -> ToolResult:
        """Read real YouTube data: channel name/description + recent video titles
        via the public RSS feed (no API key). Channel pages are JS-rendered, so we
        pull the channelId from the HTML and then read the feed."""
        import html as _html
        import re as _re

        import httpx

        ua = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
            ),
            # SOCS=CAI bypasses YouTube's EU consent wall (otherwise the page
            # redirects to consent.youtube.com with no channel data).
            "Cookie": "SOCS=CAI",
        }
        try:
            async with httpx.AsyncClient(timeout=25.0, follow_redirects=True, headers=ua) as client:
                page = await client.get(url)
                page.raise_for_status()
                raw = page.text

                def _meta(prop: str) -> str:
                    m = _re.search(
                        rf'<meta[^>]+(?:property|name)="{prop}"[^>]+content="([^"]*)"', raw
                    )
                    return _html.unescape(m.group(1)) if m else ""

                og_title = _meta("og:title")
                og_desc = _meta("og:description")

                # Single video → return title + description (transcript not available).
                if "/watch" in url or "youtu.be/" in url or "/shorts/" in url:
                    body = f"Fonte: {url}\nVideo: {og_title}\n\nDescrizione:\n{og_desc}".strip()
                    return ToolResult(
                        status="ok",
                        content=body
                        + "\n\n(Nota: la trascrizione del video non è disponibile con gli "
                        "strumenti attuali; questi sono titolo e descrizione reali.)",
                    )

                m = _re.search(r'"(?:channelId|externalId)":"(UC[\w-]{20,})"', raw) or _re.search(
                    r"channel/(UC[\w-]{20,})", raw
                )
                if not m:
                    info = f"Fonte: {url}\nCanale: {og_title}\n\n{og_desc}".strip()
                    return ToolResult(
                        status="ok",
                        content=info
                        + "\n\n(Non sono riuscito a recuperare la lista video reali del canale.)",
                    )
                channel_id = m.group(1)
                feed = await client.get(
                    f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
                )
                feed.raise_for_status()
                xml = feed.text
        except Exception as exc:
            return ToolResult(
                status="error",
                content=f"[ERRORE] Lettura YouTube non riuscita: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

        channel_name = ""
        cm = _re.search(r"<title>(.*?)</title>", xml, _re.DOTALL)
        if cm:
            channel_name = _html.unescape(cm.group(1).strip())
        entries = _re.findall(r"<entry>(.*?)</entry>", xml, _re.DOTALL)
        videos: list[str] = []
        for e in entries[:15]:
            tm = _re.search(r"<title>(.*?)</title>", e, _re.DOTALL)
            pm = _re.search(r"<published>(.*?)</published>", e, _re.DOTALL)
            if tm:
                date = (pm.group(1)[:10] if pm else "")
                videos.append(f"- {_html.unescape(tm.group(1).strip())}" + (f" ({date})" if date else ""))

        if not videos:
            return ToolResult(
                status="ok",
                content=(
                    f"Fonte: {url}\nCanale: {channel_name or og_title}\n\n"
                    "Il canale non ha video pubblici recuperabili dal feed."
                ),
            )
        return ToolResult(
            status="ok",
            content=(
                f"Fonte: {url}\nCanale YouTube REALE: {channel_name or og_title}\n"
                f"Descrizione: {og_desc}\n\n"
                f"Ultimi {len(videos)} video pubblicati (dati reali dal feed):\n"
                + "\n".join(videos)
                + "\n\nBasa l'analisi SOLO su questi titoli reali, non su supposizioni."
            ),
        )

    async def _read_github(self, url: str, max_chars: int) -> ToolResult:
        """Read real GitHub data via the public API (no key): user profile + repos,
        or a single repo with its README."""
        import base64 as _b64
        import re as _re

        import httpx

        path = url.split("github.com/", 1)[-1].strip("/")
        parts = [p for p in path.split("/") if p]
        if not parts:
            return ToolResult(
                status="error", content="[ERRORE] URL GitHub non valido.", error="validation_error"
            )
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "Caro-Agent"}
        try:
            async with httpx.AsyncClient(timeout=25.0, headers=headers) as client:
                if len(parts) == 1:
                    user = parts[0]
                    u = await client.get(f"https://api.github.com/users/{user}")
                    u.raise_for_status()
                    prof = u.json()
                    r = await client.get(
                        f"https://api.github.com/users/{user}/repos"
                        "?sort=updated&per_page=30&type=owner"
                    )
                    r.raise_for_status()
                    repos = r.json()
                    lines = [
                        f"Fonte: {url}",
                        f"Profilo GitHub REALE: {prof.get('name') or user} (@{user})",
                        f"Bio: {prof.get('bio') or '—'}",
                        f"Repo pubblici: {prof.get('public_repos')}, follower: {prof.get('followers')}",
                        "",
                        "Repository (dati reali, dal più recente):",
                    ]
                    for repo in repos:
                        if repo.get("fork"):
                            continue
                        desc = repo.get("description") or "—"
                        lang = repo.get("language") or "—"
                        stars = repo.get("stargazers_count", 0)
                        lines.append(
                            f"- {repo.get('name')} [{lang}, ⭐{stars}]: {desc}"
                        )
                    lines.append(
                        "\nAnalizza SOLO questi dati reali, non inventare progetti."
                    )
                    return ToolResult(status="ok", content="\n".join(lines)[:max_chars])

                # user/repo → details + README
                owner, repo = parts[0], parts[1]
                d = await client.get(f"https://api.github.com/repos/{owner}/{repo}")
                d.raise_for_status()
                info = d.json()
                out = [
                    f"Fonte: {url}",
                    f"Repository REALE: {info.get('full_name')}",
                    f"Descrizione: {info.get('description') or '—'}",
                    f"Linguaggio: {info.get('language') or '—'}, ⭐{info.get('stargazers_count', 0)}",
                ]
                try:
                    rd = await client.get(
                        f"https://api.github.com/repos/{owner}/{repo}/readme"
                    )
                    if rd.status_code == 200:
                        content_b64 = rd.json().get("content", "")
                        readme = _b64.b64decode(content_b64).decode("utf-8", "ignore")
                        readme = _re.sub(r"\n{3,}", "\n\n", readme).strip()
                        out.append("\nREADME:\n" + readme)
                except Exception:
                    pass
                return ToolResult(status="ok", content="\n".join(out)[:max_chars])
        except Exception as exc:
            return ToolResult(
                status="error",
                content=f"[ERRORE] Lettura GitHub non riuscita: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

    # ── Document creation ─────────────────────────────────────────────────────

    async def _create_document(self, args: dict) -> ToolResult:
        import json as _json

        from caro.documents.service import DocumentService

        fmt = str(args.get("format", "")).strip().lower()
        title = str(args.get("title", "")).strip()

        # LLMs frequently serialize the array as a JSON *string* — parse it back.
        sections = args.get("sections")
        if isinstance(sections, str):
            try:
                sections = _json.loads(sections)
            except (ValueError, TypeError):
                sections = []
        if not isinstance(sections, list):
            sections = []
        # Normalize each item to {"heading", "body"} (tolerate bare strings).
        norm: list[dict] = []
        for s in sections:
            if isinstance(s, dict):
                norm.append(
                    {"heading": str(s.get("heading", "")), "body": str(s.get("body", ""))}
                )
            elif isinstance(s, str):
                norm.append({"heading": "", "body": s})
        sections = norm

        if not fmt or not title:
            return ToolResult(
                status="error",
                content="[ERRORE] 'format' e 'title' sono obbligatori.",
                error="validation_error",
            )

        # The #1 failure mode: the model writes the real content into chat and
        # passes empty/one-line bodies, producing a near-empty file. Rather than
        # bounce it back (slow, loops, annoys the user), we GENERATE the full
        # content ourselves whenever what we got is too thin to be a real doc.
        total_body = sum(len(str(s.get("body", "")).strip()) for s in sections)
        thin = (
            not sections
            or total_body < 280
            or any(not str(s.get("body", "")).strip() for s in sections)
        )
        if thin:
            generated = await self._generate_document_sections(title, fmt, sections)
            if generated:
                sections = generated

        # Last-resort guardrail: if even generation failed and we still have no
        # real content, refuse rather than save an empty file.
        if not any(str(s.get("body", "")).strip() for s in sections):
            return ToolResult(
                status="error",
                content=(
                    "[ERRORE] Non sono riuscito a comporre il contenuto del documento. "
                    "Riprova passando sezioni con un 'body' testuale completo."
                ),
                error="empty_document",
            )

        try:
            svc = DocumentService(self._db)
            doc = await svc.create(
                user_id=self._user_id,
                tenant_id=self._tenant_id,
                fmt=fmt,
                title=title,
                sections=sections,
            )
        except ValueError as exc:
            return ToolResult(
                status="error",
                content=f"[ERRORE] {exc}",
                error="validation_error",
            )

        return ToolResult(
            status="ok",
            content=(
                f"Documento **{doc.filename}** creato e pronto qui in chat: "
                f"l'utente può visualizzarlo o scaricarlo dalla scheda allegata. "
                f"Non riscrivere il contenuto del documento nella risposta — conferma e basta.\n"
                f"[document_id: {doc.id}] — usa questo id in `email_send.attachment_document_ids` "
                f"se l'utente chiede di allegare questo documento a un'email."
            ),
            document={
                "id": str(doc.id),
                "filename": doc.filename,
                "mime_type": doc.mime_type,
                "title": doc.title,
            },
        )

    async def _create_code_file(self, args: dict) -> ToolResult:
        from caro.documents.service import DocumentService

        filename = str(args.get("filename", "")).strip()
        content = str(args.get("content", ""))
        if not filename:
            return ToolResult(
                status="error",
                content="[ERRORE] 'filename' obbligatorio (es. 'calcolatrice.html').",
                error="validation_error",
            )
        if not content.strip():
            return ToolResult(
                status="error",
                content=(
                    "[ERRORE] 'content' vuoto: scrivi il codice COMPLETO del file nel campo "
                    "'content', non nella chat."
                ),
                error="empty_document",
            )

        try:
            svc = DocumentService(self._db)
            doc = await svc.create_raw(
                user_id=self._user_id,
                tenant_id=self._tenant_id,
                filename=filename,
                content=content,
            )
        except ValueError as exc:
            return ToolResult(status="error", content=f"[ERRORE] {exc}", error="validation_error")

        return ToolResult(
            status="ok",
            content=(
                f"File **{doc.filename}** creato e pronto in chat: l'utente può scaricarlo e "
                f"aprirlo. Non riscrivere il codice nella risposta — conferma e basta.\n"
                f"[document_id: {doc.id}]"
            ),
            document={
                "id": str(doc.id),
                "filename": doc.filename,
                "mime_type": doc.mime_type,
                "title": doc.title,
            },
        )

    async def _list_documents(self, args: dict) -> ToolResult:
        from caro.documents.service import DocumentService

        try:
            limit = int(args.get("limit", 10))
        except (TypeError, ValueError):
            limit = 10
        limit = max(1, min(limit, 50))

        docs = await DocumentService(self._db).list(user_id=self._user_id)
        if not docs:
            return ToolResult(
                status="ok",
                content="Nessun documento creato finora. (Non inventare file inesistenti.)",
            )
        lines = [
            f"- {d.title} — file: {d.filename} (id: {d.id}, creato il "
            f"{d.created_at:%d/%m/%Y %H:%M})"
            for d in docs[:limit]
        ]
        return ToolResult(
            status="ok",
            content=(
                "Documenti realmente esistenti (dal più recente). Riporta SOLO questi, "
                "usa l'id con share_document per condividerli:\n" + "\n".join(lines)
            ),
        )

    async def _share_document(self, args: dict) -> ToolResult:
        import uuid as _uuid

        from caro.documents.service import DocumentService

        svc = DocumentService(self._db)
        doc = None

        doc_id = str(args.get("document_id", "")).strip()
        if doc_id:
            try:
                doc = await svc.get(user_id=self._user_id, document_id=_uuid.UUID(doc_id))
            except (ValueError, TypeError):
                doc = None

        docs = await svc.list(user_id=self._user_id)
        if doc is None and (query := str(args.get("query", "")).strip()):
            q = query.lower()
            doc = next(
                (d for d in docs if q in d.title.lower() or q in d.filename.lower()),
                None,
            )
        if doc is None and not doc_id and not str(args.get("query", "")).strip():
            # No identifier given → share the most recent document.
            doc = docs[0] if docs else None

        if doc is None:
            return ToolResult(
                status="error",
                content=(
                    "[ERRORE] Documento non trovato. Usa list_documents per vedere i file "
                    "esistenti e riprova con il document_id corretto."
                ),
                error="document_not_found",
            )

        return ToolResult(
            status="ok",
            content=(
                f"Ecco **{doc.filename}**: l'utente può aprirlo o scaricarlo dalla scheda "
                f"qui in chat. Non rigenerare il documento."
            ),
            document={
                "id": str(doc.id),
                "filename": doc.filename,
                "mime_type": doc.mime_type,
                "title": doc.title,
            },
        )

    async def _generate_document_sections(
        self, title: str, fmt: str, hint_sections: list[dict]
    ) -> list[dict] | None:
        """
        Fill in real document content when the model passed thin/empty bodies.

        Uses the existing headings as an outline when present; otherwise lets the
        model design the outline. Returns a list of {"heading", "body"} dicts, or
        None on failure (caller keeps whatever it had).
        """
        import json as _json

        from caro.privacy_router.client import ModelTier

        headings = [str(s.get("heading", "")).strip() for s in hint_sections]
        headings = [h for h in headings if h]
        outline = (
            f"Usa esattamente queste sezioni nell'ordine dato: {headings}."
            if headings
            else "Definisci tu 4-6 sezioni sensate."
        )
        is_slides = fmt == "pptx"
        body_rule = (
            "ogni 'body' è 3-5 punti elenco (uno per riga) concisi e concreti"
            if is_slides
            else "ogni 'body' è un testo di 3-6 frasi complete, informative e specifiche"
        )
        messages = [
            {
                "role": "system",
                "content": (
                    "Sei un redattore esperto. Scrivi il contenuto COMPLETO di un documento. "
                    "Rispondi SOLO con JSON valido, senza testo attorno e senza code fence. "
                    "Scrivi nella stessa lingua del titolo."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Titolo del documento: «{title}».\n"
                    f"{outline}\n"
                    f"Per ogni sezione {body_rule}. Contenuto reale e accurato, niente segnaposto.\n"
                    'Formato JSON esatto: {"sections":[{"heading":"...","body":"..."}]}'
                ),
            },
        ]
        try:
            resp = await self._pr.chat_complete(
                messages=messages, tier=ModelTier.PREMIUM, tenant_id=self._tenant_id
            )
            raw = str(resp.get("content") or "").strip()
            if not raw:
                return None
            # Tolerate ```json fences the model sometimes adds despite instructions.
            if raw.startswith("```"):
                raw = raw.strip("`")
                raw = raw[4:] if raw.lower().startswith("json") else raw
                raw = raw.strip()
            data = _json.loads(raw)
            secs = data.get("sections") if isinstance(data, dict) else None
            if not isinstance(secs, list):
                return None
            out: list[dict] = []
            for s in secs:
                if isinstance(s, dict) and str(s.get("body", "")).strip():
                    out.append(
                        {"heading": str(s.get("heading", "")), "body": str(s.get("body", ""))}
                    )
            return out or None
        except Exception:
            logger.warning("create_document.autogen_failed", title=title)
            return None

    # ── HTTP request ──────────────────────────────────────────────────────────

    async def _http_request(self, args: dict) -> ToolResult:
        import httpx

        url = args.get("url", "")
        method = str(args.get("method", "GET")).upper()
        headers = args.get("headers") or {}
        body = args.get("body")

        if not url:
            return ToolResult(
                status="error",
                content="[ERRORE] URL mancante.",
                error="validation_error",
            )

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.request(method, url, headers=headers, json=body)
            result = f"Status: {resp.status_code}\n{resp.text[:5000]}"
            return ToolResult(status="ok", content=result)
        except Exception as exc:
            return ToolResult(
                status="error",
                content=f"[ERRORE] Richiesta HTTP non riuscita: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

    # ── Python sandbox ────────────────────────────────────────────────────────

    async def _python_exec(self, args: dict) -> ToolResult:
        from caro.sandbox.executor import run_python

        code = args.get("code", "")
        timeout = min(int(args.get("timeout", 60)), 120)

        if not code.strip():
            return ToolResult(
                status="error",
                content="[ERRORE] Codice Python vuoto.",
                error="validation_error",
            )

        # Inject connector tokens as env vars
        env_vars = await self._get_connector_env_vars()

        result = await run_python(code=code, env_vars=env_vars, timeout=timeout)

        # Lead with an unambiguous status line so the LLM cannot miss failures.
        success = result["exit_code"] == 0
        status_line = (
            "✅ EXIT 0 — success" if success else f"❌ EXIT {result['exit_code']} — FAILED"
        )

        parts: list[str] = [status_line]
        if result["stdout"]:
            parts.append(f"**Output:**\n```\n{result['stdout']}\n```")
        if result["stderr"]:
            parts.append(f"**Stderr:**\n```\n{result['stderr']}\n```")
        if not result["stdout"] and not result["stderr"]:
            parts.append("*(Nessun output)*")

        tool_status: Literal["ok", "error", "partial"] = "ok" if success else "error"
        return ToolResult(
            status=tool_status,
            content="\n\n".join(parts),
            error=None if success else f"exit_code={result['exit_code']}",
        )

    async def _get_connector_env_vars(self) -> dict[str, str]:
        """Read active connector tokens and return as environment variables.

        OAuth access tokens (Google, Slack, Outlook) are refreshed transparently
        if they are expired or within the refresh buffer window, so the sandbox
        always receives a valid bearer token.
        """
        from sqlalchemy import select

        from caro.identity.models import Connector, ConnectorStatus

        env: dict[str, str] = {}
        try:
            result = await self._db.execute(
                select(Connector).where(
                    Connector.user_id == self._user_id,
                    Connector.tenant_id == self._tenant_id,
                    Connector.status == ConnectorStatus.active,
                )
            )
            connectors = result.scalars().all()
            for conn in connectors:
                if not conn.oauth_token_encrypted:
                    continue
                try:
                    from mcp_servers.gmail.oauth import (
                        decrypt_token,  # type: ignore[import-not-found]
                    )

                    token_data = decrypt_token(conn.oauth_token_encrypted)

                    if conn.provider == "imap":
                        # IMAP/SMTP credentials — plain text, no refresh needed
                        env["IMAP_HOST"] = str(token_data.get("imap_host", ""))
                        env["IMAP_PORT"] = str(token_data.get("imap_port", "993"))
                        env["IMAP_USER"] = str(token_data.get("username", ""))
                        env["IMAP_PASS"] = str(token_data.get("password", ""))
                        env["SMTP_HOST"] = str(token_data.get("smtp_host", ""))
                        env["SMTP_PORT"] = str(token_data.get("smtp_port", "587"))
                    else:
                        # OAuth token — refresh if expired or expiring soon
                        token = await _refresh_oauth_token_if_needed(conn, token_data, self._db)
                        if not token:
                            continue
                        provider_upper = conn.provider.upper().replace("-", "_")
                        env[f"{provider_upper}_TOKEN"] = token
                        # Generic aliases expected by the system prompt
                        if conn.provider in ("gmail", "google"):
                            env["GMAIL_TOKEN"] = token
                            env["GOOGLE_TOKEN"] = token
                        elif conn.provider == "slack":
                            env["SLACK_TOKEN"] = token
                        elif conn.provider == "outlook":
                            env["OUTLOOK_TOKEN"] = token
                except Exception:
                    logger.warning("tools.connector_env_var_failed", provider=conn.provider)
        except Exception:
            logger.warning("tools.connector_env_vars_failed")
        return env

    # ── Skill management ──────────────────────────────────────────────────────

    async def _skill_save(self, args: dict) -> ToolResult:
        from sqlalchemy.dialects.postgresql import insert

        from caro.orchestrator.custom_skills import CustomSkill

        skill_name = str(args.get("skill_name", "")).strip().replace(" ", "_").lower()
        description = str(args.get("description", "")).strip()
        code = str(args.get("code", "")).strip()
        params_schema = args.get("parameters_schema") or {}

        if not skill_name or not code:
            return ToolResult(
                status="error",
                content="[ERRORE] skill_name e code sono obbligatori.",
                error="validation_error",
            )

        # Block if skill_name exactly matches a built-in tool name.
        # Custom skills are deployed as skill_{name}, so there is no collision
        # unless the user literally names their skill "python_exec", "email_send", etc.
        builtin_names = {d["function"]["name"] for d in BUILTIN_TOOL_DEFINITIONS}
        if skill_name in builtin_names:
            return ToolResult(
                status="error",
                content=(
                    f"[ERRORE] Il nome '{skill_name}' è riservato a un tool built-in. "
                    "Scegli un nome diverso."
                ),
                error="validation_error",
            )

        try:
            # Upsert — update if exists
            stmt = (
                insert(CustomSkill)
                .values(
                    user_id=self._user_id,
                    tenant_id=self._tenant_id,
                    skill_name=skill_name,
                    description=description,
                    code=code,
                    parameters_schema=params_schema,
                )
                .on_conflict_do_update(
                    index_elements=["user_id", "skill_name"],
                    set_={
                        "description": description,
                        "code": code,
                        "parameters_schema": params_schema,
                    },
                )
            )
            await self._db.execute(stmt)
            await self._db.commit()
            return ToolResult(
                status="ok",
                content=f"Skill '{skill_name}' salvato. Sarà disponibile come tool nelle prossime conversazioni.",
            )
        except Exception as exc:
            logger.exception("tool.skill_save_failed")
            return ToolResult(
                status="error",
                content=f"[ERRORE] Salvataggio skill non riuscito: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

    async def _skill_list(self, args: dict) -> ToolResult:
        from sqlalchemy import select

        from caro.orchestrator.custom_skills import CustomSkill

        try:
            result = await self._db.execute(
                select(CustomSkill)
                .where(CustomSkill.user_id == self._user_id)
                .order_by(CustomSkill.skill_name)
            )
            skills = result.scalars().all()
            if not skills:
                return ToolResult(status="ok", content="Nessuno skill personalizzato salvato.")
            lines = [f"- **skill_{s.skill_name}**: {s.description}" for s in skills]
            return ToolResult(status="ok", content="## Skill personalizzati\n" + "\n".join(lines))
        except Exception as exc:
            return ToolResult(
                status="error",
                content=f"[ERRORE] Caricamento skill non riuscito: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

    # ── Connector status ──────────────────────────────────────────────────────

    async def _connector_status(self, args: dict) -> ToolResult:
        from sqlalchemy import select

        from caro.identity.models import Connector, ConnectorStatus

        try:
            result = await self._db.execute(
                select(Connector).where(
                    Connector.user_id == self._user_id,
                    Connector.tenant_id == self._tenant_id,
                )
            )
            connectors = result.scalars().all()
            if not connectors:
                return ToolResult(status="ok", content="Nessuna integrazione configurata.")

            lines = []
            for c in connectors:
                active = c.status == ConnectorStatus.active
                status_icon = "✅" if active else "❌"
                line = f"- **{c.provider}**: {status_icon} {c.status}"

                # For active connectors, show how to use them in python_exec
                if active:
                    if c.provider == "imap":
                        line += (
                            "\n  → python_exec env vars: IMAP_HOST, IMAP_PORT, IMAP_USER, IMAP_PASS"
                            "\n  → Esempio: `import os, imaplib; M = imaplib.IMAP4_SSL(os.environ['IMAP_HOST'], int(os.environ['IMAP_PORT']))`"
                            "\n  → SMTP: SMTP_HOST, SMTP_PORT"
                        )
                    elif c.provider in ("google", "gmail", "gcal"):
                        line += "\n  → python_exec env vars: GMAIL_TOKEN, GOOGLE_TOKEN (Bearer)"
                    elif c.provider == "slack":
                        line += "\n  → python_exec env vars: SLACK_TOKEN (Bearer)"
                    elif c.provider == "outlook":
                        line += (
                            "\n  → python_exec env vars: OUTLOOK_TOKEN (Bearer, Microsoft Graph)"
                        )
                lines.append(line)

            return ToolResult(status="ok", content="## Stato integrazioni\n" + "\n".join(lines))
        except Exception as exc:
            return ToolResult(
                status="error",
                content=f"[ERRORE] Controllo integrazioni non riuscito: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

    # ── Memory note ───────────────────────────────────────────────────────────

    async def _memory_note(self, args: dict) -> ToolResult:
        key = str(args.get("key", "")).strip()
        value = str(args.get("value", "")).strip()
        importance = min(10, max(1, int(args.get("importance", 7))))

        if not key or not value:
            return ToolResult(
                status="error",
                content="[ERRORE] key e value sono obbligatori.",
                error="validation_error",
            )

        try:
            from caro.memory.service import MemoryService

            mem_svc = MemoryService(self._db)
            await mem_svc.update_user_profile(
                tenant_id=self._tenant_id,
                user_id=self._user_id,
                profile_key=key,
                profile_value=value,
                confidence_signal={
                    "source": "explicit",
                    "strength": "definitive",
                    "importance": importance,
                },
                source_refs=[{"type": "explicit", "id": "agent_tool"}],
            )
            return ToolResult(status="ok", content=f"Nota salvata in memoria: {key} = {value}")
        except Exception as exc:
            logger.exception("tool.memory_note_failed")
            return ToolResult(
                status="error",
                content=f"[ERRORE] Salvataggio nota non riuscito: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

    # ── Vault (Second Brain) tools ────────────────────────────────────────────

    async def _note_search(self, args: dict) -> ToolResult:
        from caro.vault.service import NoteService

        query = str(args.get("query", "")).strip()
        if not query:
            return ToolResult(
                status="error", content="[ERRORE] query obbligatoria.", error="validation_error"
            )

        svc = NoteService(self._db)
        # Full-text first; fall back to title autocomplete so a bare keyword like
        # "vortelio" still matches a note titled "Vortelio".
        notes = await svc.search(user_id=self._user_id, q=query, limit=5)
        if not notes:
            notes = await svc.autocomplete(user_id=self._user_id, prefix=query, limit=5)
        if not notes:
            return ToolResult(
                status="ok",
                content=f"Nessuna nota trovata per '{query}'.",
            )

        blocks: list[str] = []
        for n in notes:
            body = (n.content or "").strip()
            if len(body) > 1500:
                body = body[:1500].rstrip() + "…"
            blocks.append(f"## {n.title}\n{body}")
        return ToolResult(status="ok", content="\n\n".join(blocks))

    async def _note_create(self, args: dict) -> ToolResult:
        from caro.vault.service import DuplicateNoteError, NoteService, NoteValidationError

        title = str(args.get("title", "")).strip()
        content = str(args.get("content", ""))
        tags = args.get("tags") or []
        if not title:
            return ToolResult(
                status="error", content="[ERRORE] title obbligatorio.", error="validation_error"
            )

        svc = NoteService(self._db)
        try:
            note = await svc.create_note(
                tenant_id=self._tenant_id,
                user_id=self._user_id,
                title=title,
                content=content,
                tags=[str(t) for t in tags],
                source_type="manual",
            )
        except DuplicateNoteError as exc:
            # Surface the existing id so the model can switch to note_append.
            return ToolResult(
                status="error",
                content=(
                    f"[ERRORE] Esiste già una nota '{exc.title}' (ID: {exc.existing_id}). "
                    f"Usa note_append con note_id={exc.existing_id} per aggiungere contenuto."
                ),
                error="duplicate_title",
            )
        except NoteValidationError as exc:
            return ToolResult(
                status="error", content=f"[ERRORE] {exc}", error="validation_error"
            )
        return ToolResult(
            status="ok",
            content=f"Nota '{note.title}' creata nel vault (ID: {note.id}).",
        )

    async def _note_append(self, args: dict) -> ToolResult:
        import uuid as _uuid

        from caro.vault.service import NoteService, NoteValidationError

        note_id_str = str(args.get("note_id", "")).strip()
        content = str(args.get("content", ""))
        if not note_id_str or not content.strip():
            return ToolResult(
                status="error",
                content="[ERRORE] note_id e content obbligatori.",
                error="validation_error",
            )
        try:
            note_id = _uuid.UUID(note_id_str)
        except ValueError:
            return ToolResult(
                status="error",
                content=f"[ERRORE] note_id non valido: {note_id_str}",
                error="validation_error",
            )

        svc = NoteService(self._db)
        try:
            note = await svc.append_note(
                tenant_id=self._tenant_id, note_id=note_id, content=content
            )
        except NoteValidationError as exc:
            return ToolResult(status="error", content=f"[ERRORE] {exc}", error="validation_error")
        if note is None:
            return ToolResult(
                status="error",
                content=f"[ERRORE] Nota {note_id} non trovata.",
                error="not_found",
            )
        return ToolResult(status="ok", content=f"Contenuto aggiunto alla nota '{note.title}'.")

    async def _note_update(self, args: dict) -> ToolResult:
        import uuid as _uuid

        from caro.vault.service import NoteService, NoteValidationError

        note_id_str = str(args.get("note_id", "")).strip()
        if not note_id_str:
            return ToolResult(
                status="error", content="[ERRORE] note_id obbligatorio.", error="validation_error"
            )
        try:
            note_id = _uuid.UUID(note_id_str)
        except ValueError:
            return ToolResult(
                status="error",
                content=f"[ERRORE] note_id non valido: {note_id_str}",
                error="validation_error",
            )

        tags = args.get("tags")
        svc = NoteService(self._db)
        try:
            note = await svc.update_note(
                tenant_id=self._tenant_id,
                note_id=note_id,
                title=args.get("title"),
                content=args.get("content"),
                tags=[str(t) for t in tags] if tags is not None else None,
            )
        except NoteValidationError as exc:
            return ToolResult(status="error", content=f"[ERRORE] {exc}", error="validation_error")
        if note is None:
            return ToolResult(
                status="error",
                content=f"[ERRORE] Nota {note_id} non trovata.",
                error="not_found",
            )
        return ToolResult(status="ok", content=f"Nota '{note.title}' aggiornata.")

    async def _vault_reorganize(self, args: dict) -> ToolResult:
        import json as _json

        from caro.privacy_router.client import ModelTier
        from caro.vault.service import (
            DuplicateNoteError,
            NoteService,
            NoteValidationError,
            normalize_title,
        )

        svc = NoteService(self._db)
        notes = await svc.list_notes(user_id=self._user_id)
        if not notes:
            return ToolResult(status="ok", content="Il Vault è vuoto: non c'è nulla da riorganizzare.")

        # Build the current vault snapshot for the librarian pass.
        blocks: list[str] = []
        for n in notes:
            kind = "AI" if n.source_type == "ai_extracted" else "MANUALE"
            body = (n.content or "").strip()[:1500]
            blocks.append(f'### "{n.title}" [{kind}] tag={n.tags}\n{body or "(vuota)"}')
        snapshot = "\n\n".join(blocks)
        extra = str(args.get("instructions", "")).strip()

        sys_prompt = (
            "Sei un bibliotecario che riorganizza un Vault stile Obsidian. Produci l'INSIEME "
            "COMPLETO desiderato delle note di tipo AI: note ATOMICHE (un concetto per nota), "
            "concise (~120-220 parole), strutturate con ## ed elenchi, collegate con [[Titolo]]. "
            "Crea note-INDICE (MOC) per area quando ci sono ≥2 note (es. 'indice: progetti'). "
            "Mantieni un hub 'profilo utente' come indice breve. "
            "Tag SOLO da: persona, interesse, progetto, tratto, obiettivo, strumento, file, indice, profilo. "
            "REGOLA: le note marcate [MANUALE] non vanno incluse né modificate — puoi solo "
            "collegarle con [[...]]. Fondi e deduplica; non perdere informazioni reali. "
            'Rispondi SOLO con JSON: {"notes":[{"title":"...","tags":["..."],"content":"..."}]}'
        )
        user_prompt = f"Vault attuale:\n\n{snapshot}"
        if extra:
            user_prompt += f"\n\nIndicazioni dell'utente: {extra}"

        try:
            resp = await self._pr.chat_complete(
                messages=[
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                tier=ModelTier.PREMIUM,
                tenant_id=self._tenant_id,
            )
            raw = str(resp.get("content") or "").strip()
            if raw.startswith("```"):
                raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
            data = _json.loads(raw)
        except Exception as exc:
            return ToolResult(
                status="error",
                content=f"[ERRORE] Riorganizzazione non riuscita: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

        desired = data.get("notes") if isinstance(data, dict) else None
        if not isinstance(desired, list) or not desired:
            return ToolResult(
                status="error",
                content="[ERRORE] Il riorganizzatore non ha prodotto note valide. Riprova.",
                error="empty_result",
            )

        manual_titles = {normalize_title(n.title) for n in notes if n.source_type != "ai_extracted"}
        existing_by_title = {normalize_title(n.title): n for n in notes}
        desired_titles: set[str] = set()
        created = updated = 0

        for item in desired[:30]:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title", "")).strip()
            content = str(item.get("content", "")).strip()[:18000]
            if not title or not content:
                continue
            ntitle = normalize_title(title)
            if ntitle in manual_titles:
                continue  # never overwrite a user-written note
            desired_titles.add(ntitle)
            raw_tags = item.get("tags") if isinstance(item.get("tags"), list) else None
            tags = (
                [str(t).strip().lstrip("#").lower() for t in raw_tags if str(t).strip()]
                if raw_tags
                else None
            )
            try:
                ex = existing_by_title.get(ntitle)
                if ex is not None:
                    await svc.update_note(
                        tenant_id=self._tenant_id, note_id=ex.id, content=content, tags=tags
                    )
                    updated += 1
                else:
                    await svc.create_note(
                        tenant_id=self._tenant_id,
                        user_id=self._user_id,
                        title=title,
                        content=content,
                        tags=tags,
                        source_type="ai_extracted",
                    )
                    created += 1
            except (DuplicateNoteError, NoteValidationError):
                continue

        # Archive AI notes that were merged away (not in the desired set). Manual
        # notes are never touched.
        archived = 0
        for n in notes:
            if n.source_type == "ai_extracted" and normalize_title(n.title) not in desired_titles:
                if await svc.archive_note(tenant_id=self._tenant_id, note_id=n.id):
                    archived += 1

        return ToolResult(
            status="ok",
            content=(
                f"Vault riorganizzato: {created} note create, {updated} aggiornate, "
                f"{archived} unite/archiviate. Note scritte a mano lasciate intatte. "
                f"L'utente può vederle in /vault (anche nella vista Grafo)."
            ),
        )

    # ── Background watch tools ────────────────────────────────────────────────

    async def _watch_register(self, args: dict) -> ToolResult:
        import uuid as _uuid

        from caro.background.models import BackgroundGoal
        from caro.conversation.service import ConversationService

        # Use the most recent conversation as the target for proactive messages
        conv_svc = ConversationService(self._db)
        convs = await conv_svc.list_conversations(user_id=self._user_id, limit=1)
        if not convs:
            return ToolResult(
                status="error",
                content="[ERRORE] Nessuna conversazione trovata per registrare il watch.",
                error="no_conversation",
            )
        conversation_id = convs[0].id

        try:
            goal = BackgroundGoal(
                id=_uuid.uuid4(),
                user_id=self._user_id,
                tenant_id=self._tenant_id,
                conversation_id=conversation_id,
                description=str(args.get("description", "")),
                trigger_type=str(args.get("trigger_type", "email_received")),
                trigger_config=args.get("trigger_config") or {},
                action_type=str(args.get("action_type", "notify_user")),
                action_config=args.get("action_config") or {},
                status="active",
                max_triggers=int(args.get("max_triggers", 1)),
            )
            self._db.add(goal)
            await self._db.flush()
            await self._db.commit()

            return ToolResult(
                status="ok",
                content=(
                    f"Watch registrato (ID: {goal.id}).\n"
                    f"Ti avviserò quando: {args.get('description', '')}"
                ),
            )
        except Exception as exc:
            logger.exception("tool.watch_register_failed")
            return ToolResult(
                status="error",
                content=f"[ERRORE] Registrazione watch non riuscita: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

    async def _watch_cancel(self, args: dict) -> ToolResult:
        import uuid as _uuid

        from caro.background.service import BackgroundGoalService

        goal_id_str = str(args.get("goal_id", "")).strip()
        if not goal_id_str:
            return ToolResult(
                status="error",
                content="[ERRORE] goal_id è obbligatorio.",
                error="validation_error",
            )

        try:
            goal_id = _uuid.UUID(goal_id_str)
        except ValueError:
            return ToolResult(
                status="error",
                content=f"[ERRORE] goal_id non è un UUID valido: {goal_id_str}",
                error="validation_error",
            )

        svc = BackgroundGoalService(self._db)
        cancelled = await svc.cancel(goal_id, self._user_id, self._tenant_id)
        if cancelled:
            return ToolResult(status="ok", content=f"Watch {goal_id} cancellato.")
        return ToolResult(
            status="error",
            content=f"[ERRORE] Watch {goal_id} non trovato o non ti appartiene.",
            error="not_found",
        )

    async def _watch_list(self, args: dict) -> ToolResult:
        from caro.background.service import BackgroundGoalService

        svc = BackgroundGoalService(self._db)
        goals = await svc.list_active(user_id=self._user_id, tenant_id=self._tenant_id)

        if not goals:
            return ToolResult(status="ok", content="Nessun watch attivo registrato.")

        lines = [
            f"- **{g.description}** (ID: {g.id})\n"
            f"  Trigger: `{g.trigger_type}` · Azione: `{g.action_type}` · "
            f"Scattato {g.trigger_count}/{g.max_triggers if g.max_triggers != -1 else '∞'} volte"
            for g in goals
        ]
        return ToolResult(
            status="ok",
            content="## Watch attivi\n" + "\n".join(lines),
        )

    # ── Composio action ───────────────────────────────────────────────────────

    async def _composio_action(self, action_name: str, args: dict) -> ToolResult:
        from caro.mcp_clients.composio_client import (
            ComposioConnectionRequiredError,
            execute_composio_action,
            get_server_api_key,
            initiate_connection,
        )
        from caro.orchestrator.injection_guard import sanitize_tool_result

        api_key = get_server_api_key()
        if not api_key:
            return ToolResult(
                status="error",
                content=f"[ERRORE] Tool '{action_name}' non disponibile: COMPOSIO_API_KEY non configurata.",
                error="configuration_error",
            )

        user_id = str(self._user_id) if self._user_id else "default"

        try:
            raw = await execute_composio_action(api_key, action_name, args, user_id=user_id)
            safe = sanitize_tool_result(raw, tool_name=action_name)
            logger.info("composio.action_executed", action=action_name, user=user_id[:8])
            return ToolResult(status="ok", content=safe)
        except ComposioConnectionRequiredError as e:
            callback_url = "http://localhost:8000/api/connectors/composio/callback"
            redirect_url = await initiate_connection(api_key, e.toolkit, user_id, callback_url)
            if redirect_url:
                return ToolResult(
                    status="error",
                    content=f"[ERRORE] Connessione a {e.toolkit.capitalize()} richiesta.",
                    error="connection_required",
                    connection_required={
                        "category": "composio",
                        "toolkit": e.toolkit,
                        "redirect_url": redirect_url,
                        "providers": [f"composio_{e.toolkit}"],
                    },
                )
            return ToolResult(
                status="error",
                content=f"[ERRORE] Impossibile avviare connessione per {e.toolkit}. "
                "Connetti l'account manualmente nelle impostazioni.",
                error="connection_required",
            )
        except Exception as exc:
            logger.exception("composio.action_failed", action=action_name)
            return ToolResult(
                status="error",
                content=f"[ERRORE] Composio '{action_name}' non eseguito: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )

    # ── Custom skill runner ───────────────────────────────────────────────────

    async def _run_custom_skill(self, skill_name: str, args: dict) -> ToolResult:
        from sqlalchemy import select

        from caro.orchestrator.custom_skills import CustomSkill
        from caro.sandbox.executor import run_python

        try:
            result = await self._db.execute(
                select(CustomSkill).where(
                    CustomSkill.user_id == self._user_id,
                    CustomSkill.skill_name == skill_name,
                )
            )
            skill = result.scalar_one_or_none()
            if skill is None:
                return ToolResult(
                    status="error",
                    content=f"[ERRORE] Skill '{skill_name}' non trovato.",
                    error="not_found",
                )

            # Inject args as local variables at the top of the code
            arg_injection = "# Auto-injected arguments\n"
            for k, v in args.items():
                if isinstance(v, str):
                    arg_injection += f"{k} = {v!r}\n"
                else:
                    arg_injection += f"{k} = {v!r}\n"
            full_code = arg_injection + "\n" + skill.code

            env_vars = await self._get_connector_env_vars()
            exec_result = await run_python(code=full_code, env_vars=env_vars, timeout=30)

            # Update execution count
            import datetime as _dt

            from sqlalchemy import update

            await self._db.execute(
                update(CustomSkill)
                .where(CustomSkill.id == skill.id)
                .values(
                    execution_count=CustomSkill.execution_count + 1,
                    last_executed_at=_dt.datetime.now(_dt.UTC),
                )
            )
            await self._db.commit()

            success = exec_result["exit_code"] == 0
            status_line = (
                "✅ EXIT 0 — success" if success else f"❌ EXIT {exec_result['exit_code']} — FAILED"
            )
            parts = [status_line]
            if exec_result["stdout"]:
                parts.append(f"**Output:**\n```\n{exec_result['stdout']}\n```")
            if exec_result["stderr"]:
                parts.append(f"**Stderr:**\n```\n{exec_result['stderr']}\n```")
            if not exec_result["stdout"] and not exec_result["stderr"]:
                parts.append("*(Nessun output)*")
            skill_status: Literal["ok", "error", "partial"] = "ok" if success else "error"
            return ToolResult(
                status=skill_status,
                content=f"**Skill '{skill_name}'**\n\n" + "\n\n".join(parts),
                error=None if success else f"exit_code={exec_result['exit_code']}",
            )
        except Exception as exc:
            logger.exception("tool.custom_skill_failed", skill_name=skill_name)
            return ToolResult(
                status="error",
                content=f"[ERRORE] Esecuzione skill '{skill_name}' non riuscita: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )
