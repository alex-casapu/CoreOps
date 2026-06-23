# Post-MVP Roadmap

Non da pianificare ora. Documentato per riferimento futuro.
Riferimento: `docs/01-product-definition.md` sezione 7.

---

## Priorità (in ordine)

1. **Trascrizione real-time meeting** con flow di consenso GDPR-compliant
2. **App mobile + voce completa** (input + output audio), come pacchetto coerente
3. **Integrazione CRM** iniziando da HubSpot
4. **Slack/Teams** come canali di lettura
5. **Workspace condiviso / Business tier** con RBAC base

---

## Autopilot (v2)

Dopo MVP stabile e 2-3 settimane di dati reali:
- Whitelist esplicita per categorie sicure (es. riunioni interne ricorrenti, conferme ricezione)
- Suggerimento whitelist all'utente dopo N giorni di pattern stabili
- Mai apprendimento autonomo del cosa autopilotare
- Gate parallelo, non modifica dell'Action Gate esistente (ADR-008)

---

## Business tier (post-MVP)

- Workspace condiviso con RBAC base
- Memoria workspace condivisa
- Audit log esteso
- Onboarding assistito

## Enterprise (molto post-MVP)

- Privacy hybrid tier: modelli locali per dati sensibili
- Data residency UE certificata
- SSO/SAML
- DPA personalizzato
- Self-hosting opzionale del memory layer
