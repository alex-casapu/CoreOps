# Product Definition Document — v1.0

> **Stato**: chiuso (Fase 1 completata)
> **Data**: maggio 2026
> **Owner**: Alex
> **Versione**: 1.0

---

## 1. Posizionamento — una riga

Assistente AI per **C-level senza assistente personale dedicato**. Legge le mail, prepara le risposte nel tuo stile, gestisce calendario e viaggi, ricorda tutto delle tue persone. **Non agisce mai senza la tua approvazione.**

---

## 2. Profilo utente target (ICP)

**Profilo primario.** C-level (CEO, CFO, COO, CTO, founder, direttore generale) in azienda di qualsiasi dimensione, 35-55 anni, **senza assistente personale dedicato**. Italia come mercato iniziale.

**Stack tipico.** Gmail o Outlook + Google Calendar o Outlook + Teams o Slack + tool verticali.

**Comportamento.** Prende decisioni veloci. Valuta strumenti in 10 minuti. Bassa tolleranza per friction.

**Trust building.** Soglia di fiducia bassa all'inizio, alta dopo 2-3 settimane senza incidenti.

**Budget mentale.** 50-200€/mese (Pro) personali. Budget aziendali Business/Enterprise sostenuti senza difficoltà se vede valore.

**Profili secondari** (validi ma non target principale).
- Solo-preneur e consulenti senior con dinamica da C-level.

---

## 3. Il problema vero che risolve

Tre attività che consumano il tempo del C-level senza assistente:

1. **Triage** — decidere cosa merita attenzione tra mail, notifiche, inviti calendario, richieste interne ed esterne.
2. **Preparazione** — avere il contesto giusto al momento giusto (chi è la persona, qual è lo storico, qual è lo stato di una trattativa o di un progetto).
3. **Esecuzione di routine** — rispondere a mail standard, organizzare viaggi, fissare riunioni, fare ricerca informativa di base.

**Tutto il prodotto si misura su queste tre attività.** Una feature che non serve a triage/preparazione/esecuzione **non entra**.

---

## 4. I cinque principi gerarchici

In ordine di priorità. **Quando due principi confliggono, vince quello sopra.**

### 1. Non causare danni
Mai inviare mail, accettare riunioni, prenotare viaggi o eseguire azioni esterne senza approvazione esplicita dell'utente **nel MVP**. La fiducia si perde in un incidente visibile, si conquista in centinaia di azioni invisibili corrette.

### 2. Onestà sui limiti
Se non sa fare qualcosa, lo dice. Se non è sicuro, lo dice. Se ha dubbi su una mail, chiede. **Mai inventare, mai bluffare, mai improvvisare in zone rischiose.**

### 3. Rispetto del tempo dell'utente
Interazioni brevi e dense. Niente preamboli, niente "spero tu stia bene." **Solo essenziale.**

### 4. Adattamento, non personalizzazione esplicita
L'utente non configura preferenze. Il sistema impara osservando. Configurazione esplicita solo per cose che richiedono autorizzazione legale (consensi, connessioni di account).

### 5. Proattività su preparazione, mai su esecuzione
Anticipa bisogni informativi ("hai una call con Marco tra 30 minuti, ecco il contesto"). **Non anticipa azioni verso il mondo esterno.** Proattivo internamente, cauto esternamente.

---

## 5. Capability del MVP in tre livelli di rischio

### Livello A — Letture e analisi (rischio nullo)
> Il sistema fa, l'utente riceve.

- Lettura, categorizzazione e prioritizzazione mail con frequenza configurabile
- Riassunti di mail, thread, documenti, conversazioni
- Ricerca attiva su richiesta: web research, report informativi, raccolta informazioni per viaggi (modalità, destinazioni, alloggi — **senza prenotare**)
- Rassegna stampa passiva personalizzata da fonti dichiarate dall'utente (X, Reddit, LinkedIn, giornali via RSS/web)
- Processing di registrazioni meeting **caricate manualmente**: trascrizione, estrazione decisioni, action items, fatti rilevanti
- Knowledge base interrogabile: "chi è Marco Bianchi?", "cosa abbiamo detto a Acme l'ultima volta?", "qual è lo stato del progetto X?"
- **People graph interna** costruita automaticamente da segnali mail+calendar (signature, dominio, frequenza, contesto, sentiment, ultimi topic)

### Livello B — Proposte (rischio basso)
> Il sistema prepara, l'utente approva o modifica.

- Bozze di risposta alle mail nel tono e stile dell'utente, basate sullo storico delle interazioni con quella persona
- Proposte di riorganizzazione calendario (spostamenti, accorpamenti, slot per focus time)
- Proposte di itinerario di viaggio complete (volo/treno, hotel, trasferimenti) come piano da approvare
- Suggerimenti su come gestire un thread complesso

### Livello C — Azioni esterne (rischio alto)
> Sempre con conferma esplicita nel MVP.

- Invio mail (**solo dopo conferma umana, sempre, nel MVP**)
- Accettazione/declino riunioni (solo dopo conferma)
- Creazione/spostamento eventi calendario (solo dopo conferma)
- **Nessuna prenotazione viaggio in autonomia**, neppure con conferma — sempre l'utente esegue la prenotazione finale tramite link/info preparati

> **v2 (post-MVP)**: si introdurrà autopilot opzionale con **whitelist esplicita** per categorie sicure (es. accettare riunioni interne ricorrenti, rispondere a conferme di ricezione standard). **Mai apprendimento autonomo del cosa autopilotare.**

---

## 6. Cosa il MVP NON fa, esplicitamente

- ❌ **Output vocale (TTS)** — nessuna riproduzione audio dell'assistente
- ❌ **Mobile app nativa** — solo web responsive
- ❌ **Trascrizione real-time di meeting in corso** — solo upload post-meeting di registrazioni o trascrizioni esistenti
- ❌ **Integrazione nativa con CRM esterni** — solo people graph interna
- ❌ **Multilingua oltre IT/EN**
- ❌ **Multi-account / workspace condiviso** — solo singolo utente, singolo workspace
- ❌ **Marketplace di skill o configurazione workflow dall'utente**
- ❌ **Generazione autonoma di nuove primitive** — solo composizione di primitive esistenti scritte dal team
- ❌ **Integrazione con tool verticali oltre Gmail/Outlook + Calendar** — niente Slack/Teams/Notion/Linear nel MVP
- ❌ **Autopilot su azioni esterne** — sempre human-in-the-loop nel MVP

---

## 7. Roadmap immediata (ASAP post-MVP)

In ordine di priorità per i mesi 4-6 dopo lancio MVP:

1. **Trascrizione real-time meeting** con flow di consenso GDPR-compliant
2. **App mobile + voce completa (input e output)**, come pacchetto coerente
3. **Integrazione CRM**, iniziando da HubSpot
4. **Slack/Teams** come canali di lettura
5. **Workspace condiviso / Business tier**

**Niente di tutto questo nel MVP. Tutto questo in roadmap dichiarata.**

---

## 8. Feedback loop e apprendimento

Il sistema **impara osservando il comportamento**, non chiedendo feedback:

- Utente invia bozza senza modifiche → la bozza era buona, rinforza il pattern
- Utente modifica prima di inviare → impara dal diff
- Utente cancella e riscrive → la bozza era sbagliata, registra l'errore
- Utente ignora una categoria di mail → impara che si può deprioritizzare

**Feedback esplicito** riservato a tre momenti:
- Onboarding iniziale
- Dopo errore evidente
- Check settimanale opzionale

**Mai feedback inline su ogni azione.**

---

## 9. Evoluzione limitata: definizione netta

### Adaptation (sì, automatica)
Il sistema modula tono, priorità, abitudini di scrittura sulla base dell'osservazione. **Cambia come fa le cose che già fa.**

### Capability extension (no, mai automatica)
Il sistema **non si dà nuove capability autonomamente**. Nuove capability arrivano solo da:
- (a) sviluppatori che le aggiungono al catalogo
- (b) utente che le attiva esplicitamente
- (c) sistema che le propone all'utente e l'utente le approva esplicitamente

---

## 10. Modello di business

### Pro (B2C/prosumer) — 49€/mese
- Singolo utente, Google o Microsoft
- Tutte le feature MVP
- Cloud-only (Sonnet premium + GPT-4o-mini economico)
- Memoria illimitata
- 100 azioni proposte/giorno

### Business — 149€/mese per utente, minimo 3 utenti *(post-MVP)*
- Workspace condiviso, RBAC base
- Memoria del workspace condivisa
- Audit log
- Onboarding assistito

### Enterprise — da 50k€/anno custom *(post-MVP, post-Business)*
- Tier privacy hybrid attivo, modelli locali per dati sensibili
- Data residency UE
- SSO/SAML
- DPA personalizzato
- Self-hosting opzionale del memory layer

> Numeri da rivedere con i primi 5-10 clienti.

---

## 11. Differenziazione competitiva

| vs | Differenziazione |
|---|---|
| ChatGPT/Claude/Gemini standalone | Memoria persistente strutturata, connesso ai tool reali dell'utente, agisce su input passivi (mail in arrivo) non solo attivi |
| Superhuman/Shortwave | Non solo mail client, gestisce tutto il workflow knowledge work |
| Motion/Reclaim | Non solo calendario, integra mail+calendar+ricerca+memoria |
| Mem/Reflect/mem0 | Non solo memoria, agisce |
| EA umana | 24/7, costo 100x inferiore, scalabile (ma non fa azioni fisiche) |

**Rischio competitivo strategico** a 12-24 mesi: Microsoft Copilot, Google Duet/Gemini Workspace.
**Vantaggio difendibile**: indipendenza dal provider mail/calendar, memoria che non vive nel loro stack, focus verticale sul ruolo C-level.

---

## 12. Rischi di prodotto identificati

| # | Rischio | Mitigazione |
|---|---------|-------------|
| 1 | **Reputazionale catastrofico** — AI che invia mail a nome di un C-level può causare incidenti pubblici | Human-in-the-loop ferreo, mai eccezioni nel MVP |
| 2 | **Costo LLM su utenti pesanti** — può costare 20€/giorno solo in token | Tiering aggressivo modelli, caching, rate limit per tier |
| 3 | **GDPR/privacy** — data processor con responsabilità seria | DPA pronto dal giorno 1, audit log, data residency UE, processo cancellazione verificabile |
| 4 | **Lock-in provider Google/Microsoft** | Astrazione netta tra connettori e core logica |
| 5 | **Trust building lento** — nessun C-level si fida al giorno 1 | Onboarding che mostra valore in 10 minuti, progressive unlock dopo X giorni senza errori |

---

## 13. Criteri di successo MVP

Definiti in modo verificabile:

### Tecnico
Il sistema processa correttamente **95%+ delle mail** in input senza errori critici (mail persa, mail mal categorizzata in modo grave, draft inviato per errore — **quest'ultimo deve essere zero**).

### Adozione personale (dogfooding)
Tu (primo utente) usi il sistema **almeno una volta al giorno per 14 giorni consecutivi** senza tornare a Gmail nudo.

### Beta
**5 utenti beta** non-Alex lo usano almeno **3 giorni a settimana per 3 settimane consecutive**.

### Conversione
Almeno **2 dei 5 beta** sono disposti a pagare 49€/mese dopo il periodo gratuito.

> Se questi criteri non sono raggiunti in 8 settimane post-launch MVP, si torna alla Fase 1 a rivedere il prodotto.

---

## Storico decisioni di prodotto (ADR-P)

- **ADR-P1** — Profilo utente = C-level senza assistente personale
- **ADR-P2** — Human-in-the-loop ferreo nel MVP, autopilot solo in v2
- **ADR-P3** — Uncertainty come comportamento, non come score numerico
- **ADR-P4** — Niente generazione autonoma di nuove primitive, solo composizione
- **ADR-P5** — People graph interna come sostituto temporaneo dell'integrazione CRM

---

*Fine documento. v1.0 — chiuso.*
