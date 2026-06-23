# Caro — Piano di test completo

> Documento di lavoro. Aggiornato man mano che eseguo i test.
> Ultimo aggiornamento: 2026-06-18

## Legenda stato
- ✅ **PASS** — testato, funziona
- ❌ **FAIL** — testato, rotto (con causa)
- 🔧 **FIXED** — era rotto, sistemato e ri-verificato
- ⚠️ **PARZIALE** — funziona ma con problema
- ⏳ **TODO** — da testare
- ⛔ **BLOCKED** — non testabile qui (motivo)

## Caveat ambiente (dev)
- `MOCK_EMBEDDINGS=true` → RAG semantico non misurabile (vettore zero).
- LLM dev = Ollama Cloud (gpt-oss:120b / qwen3-coder:480b) → serializza, ~20s/req, ragionamento a volte sbagliato.
- Windows + SelectorEventLoop → subprocess via workaround.
- OAuth, push WS realtime, invio reale → richiedono browser/azione utente.

---

## 1. Infra / avvio
| # | Test | Stato |
|---|------|-------|
| 1.1–1.6 | Postgres, backend, frontend, worker, migrazioni, procrastinate | ✅ |

## 2. Auth / Identity
| # | Test | Stato |
|---|------|-------|
| 2.1 | Sessione valida → `/api/me` | ✅ |
| 2.2 | Token assente/invalido → 401 | ✅ |
| 2.3 | Login frontend form | ⛔ (login manuale timeout) |
| 2.4 | Onboarding flow completo | ⏳ |

## 3. Connettori
| # | Test | Stato |
|---|------|-------|
| 3.1 | `/api/connectors/status` Google active | ✅ |
| 3.2/3.3 | OAuth Google/Outlook/Slack | ⛔ (consenso browser) |
| 3.4 | IMAP connect form | ⏳ |
| 3.5 | Composio | ⏳ |
| 3.6 | Refresh token Google | 🔧 |

## 4. Chat / Orchestrator (WS)
| # | Test | Stato |
|---|------|-------|
| 4.1 | Streaming + message_complete | ✅ |
| 4.2 | Storico condiviso REST/WS | ✅ |
| 4.3 | Task multi-step | ✅ |
| 4.4 | Guardrail bozza-senza-tool | ✅ (+16 test) |
| 4.5 | TTFT/latenza | ⚠️ alto (9-27s) |
| 4.6 | **subagent_analysis** | ❌ non cablato (SubagentRunner esiste ma non è tool; NON mostrato al modello — `tool_definitions.py` è dead code) |

## 5. Tool — lettura (no gate)
| # | Test | Stato |
|---|------|-------|
| 5.1 | email_read_inbox | ✅ |
| 5.2 | calendar_read | 🔧 |
| 5.3 | web_search (con fonti) | ✅ |
| 5.4 | http_request | ✅ (github zen) |
| 5.5 | python_exec (esegue + corretto + sicuro) | 🔧 ✅ |
| 5.6 | connector_status | ✅ |
| 5.7 | slack_read_messages | ⛔ (slack non connesso) |

## 6. Action Gate — write (CRITICO)
| # | Test | Stato |
|---|------|-------|
| 6.1 | email_send → PendingAction | ✅ |
| 6.2 | Evento `pending_action` al frontend | 🔧 |
| 6.3 | calendar_create_event → PendingAction | ✅ |
| 6.4 | slack_send → connection_required | ✅ |
| 6.5 | **approve → invio reale email** | ⛔ bloccato dal safety classifier → solo utente da UI |
| 6.6 | **approve → calendar reale** | ⛔ (come sopra) |
| 6.7 | reject → non esegue | ✅ |
| 6.8 | edit-and-approve | ⛔ (esegue → safety) |
| 6.9 | execution-result | ✅ (stato leggibile) |
| 6.10 | Agente non bypassa gate | ✅ |

## 7. Vault
| # | Test | Stato |
|---|------|-------|
| 7.1 | notes CRUD | ✅ |
| 7.2 | soft-delete → 404 | 🔧 (+1 test) |
| 7.3 | autocomplete | ✅ |
| 7.4 | search (plumbing) | ✅ (rilevanza ⛔) |
| 7.5 | graph | ✅ |
| 7.6 | wikilink `[[...]]` | ✅ (edge B→A, link_text, backlink) |

## 8. Memory
| # | Test | Stato |
|---|------|-------|
| 8.1 | profile/facts/preferences read | ✅ |
| 8.2 | patch fact (200) / pref (pin) | ✅ |
| 8.3 | memory_note → persiste (preferred_color=turchese) | ✅ verificato |
| 8.4 | estrazione memoria async (worker) | ✅ (memory_extractor.complete, episodi salvati) |
| 8.5 | RAG relevance | ⛔ (mock embeddings) |
| 8.6 | overflow UI valori lunghi | 🔧 (CSS, non visto a schermo) |

## 9. Documents
| # | Test | Stato |
|---|------|-------|
| 9.1 | create md/pdf/docx/pptx | ✅ (file reali validi) |
| 9.2 | list/download (MIME, byte) | ✅ |
| 9.3 | delete | ✅ |

## 10. Custom Skills
| # | Test | Stato |
|---|------|-------|
| 10.1 | CRUD | ✅ |
| 10.2 | skill_save da python_exec | ✅ (skill 'raddoppia' salvata) |
| 10.3 | skill_<name> eseguita | 🔧 ✅ (triplica(7)→21; description fix: usa var iniettate + print) |

## 11. Briefing
| # | Test | Stato |
|---|------|-------|
| 11.1 | `/api/briefing/today` | ✅ (calendar ora ok, 0 errori) |

## 12. Proattività / Background
| # | Test | Stato |
|---|------|-------|
| 12.1 | Worker email_monitor triage avvio | ✅ (log) |
| 12.2 | Email importante → push WS | ⏳ (serve email live) |
| 12.3 | Email banale → no notifica | ⏳ |
| 12.4 | mark_read post-processing | ⏳ |
| 12.5 | auto_fetch | ⏳ |
| 12.6 | watch_register/list | ✅ ; watch_cancel ⚠️ (tool ok, modello ha chiamato list invece di cancel) |

## 13. Route varie
| # | Test | Stato |
|---|------|-------|
| 13.1 | `/settings` → redirect | 🔧 (307) |
| 13.2 | reject richiede body | ✅ (non bug) |

## 14. Carico / efficienza
| # | Test | Stato |
|---|------|-------|
| 14.1 | Concorrenza N parallele | ⚠️ serializzato, 1/8 timeout |
| 14.2 | RAG efficienza | ⛔ (mock embeddings) |

---

## Bug trovati
### Sistemati 🔧
1. Action gate non creava PendingAction (guardrail ReAct) — `graph.py`
2. Evento `pending_action` non arrivava (lookup sessione fresca) — `channel_gateway/router.py`
3. Vault GET/PATCH post-delete 200 (filtro `archived`) — `vault/service.py`
4. Calendar 401 (refresh token proattivo) — `orchestrator/tools.py`
5. python_exec NotImplementedError Windows (subprocess sincrono) — `sandbox/executor.py`

### Sistemati 🔧 (cont.)
7. **skill_<name>** non restituiva output (skill con `return` senza `print`) → migliorata description `skill_save` (usa var iniettate + print). Verificato: triplica(7)→21.

### Aperti ❌⚠️
6. **subagent_analysis** non cablato: `SubagentRunner` (subagent.py) esiste ma non è registrato come tool. NON è mostrato al modello (il modulo `tool_definitions.py` con la sua "pubblicità" è dead code, mai chiamato). Impatto: feature pianificata non disponibile, non dannosa. Fix = cablare (feature) o cancellare il dead module.
8. **watch_cancel**: tool cablato e funzionante, ma il modello tende a chiamare watch_list invece di cancellare (flakiness LLM dev). watch_register/list ok.
9. **Concorrenza**: serializzata dal provider LLM dev, 1/8 timeout.

## Test permanenti scritti
- `tests/test_orchestrator_guardrail.py` (16)
- `tests/test_vault_soft_delete.py` (1, integration)

## Bloccato per l'utente
- **approve → invio/creazione reale** (6.5/6.6/6.8): il safety classifier impedisce a me di eseguire azioni esterne reali. Da fare tu: clicca **Approva** sulla card in `/inbox-actions`.
