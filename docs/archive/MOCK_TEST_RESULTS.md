# Fluxura — Mock Test Results: gate M0

**Data del collaudo:** 25 dicembre 2026  
**Progetto:** Fluxura Project  
**Versione del report:** 1.0  
**Milestone:** M0 — Perimetro e criteri fiscali (prerequisito per `0.2.0`)  
**Baseline prevista:** commit [`8730a29`](https://github.com/murador/fluxura/commit/8730a296b3f7177820c914ef7c29cdac92e07f25), 20 dicembre 2026  
**Ambiente:** Killercoda / Kubernetes, namespace `fluxura`  
**Esito:** **PASS — 12/12 scenari del gate reviewer. M0 complessiva ancora aperta.**

## 1. Executive summary

La sessione ha verificato il nuovo flusso di revisione delle fatture XML introdotto dal commit del 20 dicembre: ingestione JSON, calcolo, generazione, validazione XSD e revisione autenticata. Il sistema non deve impostare `verificata` per il solo superamento della validazione tecnica e non deve trasmettere il documento via PEC/SDI nel perimetro in esame.

Il riepilogo del terminale fornito dall'operatore riporta **12/12 test superati (100%)**. In particolare, la prova distingue il rifiuto dalla rigenerazione del documento: il rifiuto non modifica i byte XML né il loro SHA-256; una revisione identica rimane rifiutata, mentre una modifica effettiva produce un nuovo hash da approvare.

È emersa un'anomalia non bloccante per la suite ma rilevante per la diagnosi: il testo dell'eccezione XSD restituita dal task Celery appare separato carattere per carattere da `; `. La causa più probabile riguarda la ricostruzione dell'eccezione `XmlValidationError`; occorre confermarla e correggerla.

## 2. Metodo e perimetro della prova

| Componente | Modalità |
|---|---|
| Kubernetes, worker Celery, Redis, PostgreSQL | Reali, nel laboratorio temporaneo |
| Calcolo fiscale e generazione XML | Codice applicativo reale |
| Validazione XSD FatturaPA | Schema incluso nel progetto, non mock |
| API FastAPI | `TestClient` nel pod worker; non costituisce prova del networking HTTP tra pod |
| Reviewer | Simulato tramite token Bearer di laboratorio, identità `reviewer-lab` |
| Dati delle fatture | Sintetici, nessun dato di produzione |
| Invio PEC/SDI | Fuori perimetro; nessuna prova di trasmissione reale |

Il test esercita una catena Celery asincrona reale e verifica lo stato persistito tramite `InvoiceRepository`. Non è un test unitario isolato né un collaudo di produzione. Non verifica l'ingestione PostgreSQL come sorgente delle fatture, l'accesso via rete a un'API separata, la condivisione dello storage tra pod, il riavvio del cluster, la tenuta sotto carico o la conformità fiscale sostanziale.

### 2.1 Riproduzione

In un playground Kubernetes di Killercoda con Docker, dalla root del repository:

```bash
git clone https://github.com/murador/fluxura.git
cd fluxura
git checkout --detach 8730a296b3f7177820c914ef7c29cdac92e07f25
IMAGE_NAME=fluxura:m0-8730a29 bash scripts/killercoda/start.sh
kubectl -n fluxura get pods
```

Copiare lo [script di test preparato per la sessione](https://chatgpt.com/library?file_id=libfile_28058bd8fc908191b878194322bb5cf6&account_id=personal) nella directory `scripts/` del checkout di laboratorio. Eseguire esclusivamente su dati sintetici:

```bash
bash scripts/fluxura-m0-mock-test.sh
```

Lo script attende i rollout e PostgreSQL, applica `alembic upgrade head`, verifica il ping del worker e avvia i 12 scenari con identificativi fattura casuali non già presenti. Inizialmente l'esecuzione mediante `sh` ha prodotto `set: Illegal option -o pipefail`; il problema è stato superato utilizzando Bash, richiesto anche dagli array nello script. Non è un difetto del flusso di fatturazione.

Per conservare le evidenze in una nuova esecuzione:

```bash
set -o pipefail
{ date -Is; git rev-parse HEAD; kubectl -n fluxura get pods -o wide; } | tee fluxura-environment.log
bash scripts/fluxura-m0-mock-test.sh 2>&1 | tee fluxura-m0-test.log
```

## 3. Esiti dei 12 scenari

La colonna Esito deriva dal riepilogo finale del test runner (12/12); le singole asserzioni sono ricostruite dallo script. L'estratto fornito contiene direttamente le righe PASS T11 e T12, non il log completo T01–T10. I test sono fail-fast: il riepilogo è stampato dopo il superamento di tutte le asserzioni.

| ID | Scenario e input | Criterio verificato dallo script | Esito |
|---|---|---|---|
| T01 | Fattura JSON valida: 2 × 100 EUR, sconto 5%, IVA 22% | Task `SUCCESS`; totale XML `231.80`; stato `xml_generato`, review `in_attesa` | PASS |
| T02 | Lettura XML e decisione senza token; lettura con token errato | HTTP 401; accesso e decisione non autenticati bloccati nei casi provati | PASS |
| T03 | Download dell'XML corrente | SHA-256 calcolato sui byte uguale a `X-Output-SHA256` ed ETag | PASS |
| T04 | Approvazione con identità falsificata e poi token valido | Campo `reviewer_id` iniettato respinto (422); approvazione 200, identità dal token, data di review presente, stato `verificata` | PASS |
| T05 | Revisione prima del rifiuto; rifiuto senza motivazione | HTTP 409 e 422 rispettivamente; fattura ancora in attesa | PASS |
| T06 | Rifiuto con motivazione | HTTP 200; motivazione e reviewer registrati; stato `xml_generato`, XML e hash invariati; successiva approvazione della versione rifiutata respinta (409) | PASS |
| T07 | Nuova elaborazione del payload identico dopo il rifiuto | Richiesta accodata (202), task `FAILURE` attesa; stesso hash e byte XML; review resta `rifiutata` | PASS |
| T08 | Correzione del prezzo unitario da 100 a 90 EUR | Task `SUCCESS`; XML e hash diversi; nuova review `in_attesa`, stato `xml_generato` | PASS |
| T09 | Approvazione con hash H1 mentre H2 è corrente | HTTP 409; nuova versione resta in attesa | PASS |
| T10 | Approvazione con hash H2 corrente | HTTP 200 e stato `verificata` | PASS |
| T11 | Fattura con CAP cedente `ABCDE` | Task `FAILURE` attesa; stato `errore_validazione`, diagnostica DB non vuota, API review 409 | PASS |
| T12 | Consultazione delle revisioni H1 e H2 mediante repository | H1 `rifiutata` con motivazione; H2 `approvata`; entrambe con data di review | PASS |

### 3.1 Controllo economico del caso T01

| Grandezza | Calcolo | Valore atteso |
|---|---|---:|
| Lordo della riga | 2 × 100 | 200,00 EUR |
| Sconto | 200 × 5% | 10,00 EUR |
| Imponibile | 200 − 10 | 190,00 EUR |
| IVA | 190 × 22% | 41,80 EUR |
| Totale documento | 190 + 41,80 | 231,80 EUR |

Lo script asserisce direttamente il totale del documento e la conclusione positiva della fase XSD; le singole grandezze della tabella spiegano il risultato atteso. Questo caso non sostituisce l'approvazione formale delle regole fiscali.

## 4. Flusso del reviewer e proprietà dimostrate

```mermaid
flowchart TD
  A[Ingestione JSON] --> B[Calcolo e generazione XML H1]
  B --> C{Validazione XSD}
  C -->|Non conforme| E[errore_validazione]
  C -->|Conforme| D[xml_generato / in_attesa]
  D --> F{Decisione autenticata}
  F -->|Approvazione H1| G[verificata]
  F -->|Rifiuto motivato| H[xml_generato / rifiutata]
  H --> I[Revisione del payload]
  I -->|XML identico: H1| J[FAILURE attesa; H1 resta rifiutata]
  I -->|XML modificato: H2| K[Nuova validazione XSD]
  K -->|Non conforme| E
  K -->|Conforme| L[xml_generato / in_attesa H2]
  L -->|Hash H1| M[HTTP 409; H2 resta in attesa]
  L -->|Approvazione H2| G
```

**Conclusione sullo SHA-256:** `H = SHA256(byte_XML)`. Il rifiuto registra una decisione nel database, non modifica il file. A parità di byte, H1 rimane identico; una decisione negativa non può essere aggirata ripetendo lo stesso payload. Nel caso testato, una modifica del prezzo produce H2 diverso e non eredita la decisione relativa a H1. Non è stata verificata la concorrenza di più revisioni o l'alterazione del file fra lettura e approvazione.

## 5. Anomalia diagnostica — M0-D01

**Stato:** aperta. **Priorità proposta:** P1, da risolvere prima del collaudo di affidabilità/chiusura tecnica.

Estratto dell'output condiviso dall'operatore (riportato senza completare il testo troncato):

```text
b01 FAILURE r; i; g; a;  ; 2; 6; ,;  ; c; o; l; o; n; n; a;  ; 0; :;  ; E; l; e; m; e; n; t;  ; '; C; A; P; '; :;  ; [; f; a; c; e; t;  ; '; p; a; t; t; e; r; n; '; ];  ; T; h; e;  ; v; a; l; u; e;  ; '; A; B; C; D; E; ';  ; i; s;  ; n; o; t;  ; a; c; c; e; p; t; e; d;  ; b; y;  ; t; h; e;  ; p; a; t; t; e; r;
PASS T11 XML non conforme
PASS T12 storico audit
TUTTI I TEST SUPERATI — 12/12
```

### 5.1 Atteso e osservato

- **Atteso:** il task di verifica fallisce per il CAP non conforme allo schema XSD e conserva una diagnosi leggibile (elemento CAP, linea, vincolo violato).
- **Osservato:** il fallimento funzionale è corretto e T11 passa, ma la stringa restituita dal result backend è frammentata carattere per carattere.
- **Impatto:** minore leggibilità della diagnosi e difficoltà di analisi in operations/Flower. La prova controlla che il campo DB `error` sia non vuoto, non che sia leggibile. Non è stato acquisito il traceback completo né confrontato il testo DB con quello restituito da Celery.

### 5.2 Ipotesi tecnica da verificare

In `src/fluxura/services/verification.py`, `XmlValidationError` riceve una lista di `XsdError`, conserva `errors` e inizializza `ValueError` con un messaggio già formattato usando `"; ".join(str(e) for e in errors)`. Se Celery ricostruisce l'eccezione da `args`, che contiene il messaggio testuale, il costruttore può ricevere una stringa anziché la lista. Il join di una stringa itera sui singoli caratteri, spiegando il sintomo. Questa è una diagnosi plausibile, non ancora confermata con un test di serializzazione sul runtime effettivo.

### 5.3 Piano di correzione e accettazione

1. Riprodurre il problema con un test unitario di ricostruzione dell'eccezione e con Celery/Redis reali; registrare `type`, `args`, `str` e il traceback (senza dati sensibili).
2. Confrontare `str(exc)` prima del trasporto, il valore restituito da `AsyncResult.get(propagate=False)` e `invoice_processing_state.error`.
3. Rendere il contratto dell'eccezione compatibile con il percorso di serializzazione realmente utilizzato, distinguendo messaggio da eventuali dettagli strutturati. Non limitarsi a rimuovere i separatori dal log.
4. Aggiungere un test regressivo che fallisca se il messaggio viene frammentato o perde il riferimento al CAP, e ripetere T11 e l'intera suite.
5. Chiudere M0-D01 soltanto con stato `errore_validazione` ancora corretto, task `FAILURE` atteso, diagnostica leggibile nel backend e nel DB e nessuna regressione funzionale.

## 6. Stato rispetto ai criteri formali di M0

Riferimento: [Fluxura-M0-perimetro-e-criteri-fiscali.md](https://chatgpt.com/library?file_id=libfile_f54c34ec1044819193fb782e10a9f725&account_id=personal), proposta del 6 dicembre, precedente all'implementazione del reviewer. Il nuovo test aggiorna l'evidenza tecnica sulla revisione, non sostituisce le decisioni formali previste dal piano.

| Criterio | Stato al 25/12/2026 | Evidenza necessaria per chiudere |
|---|---|---|
| Gate reviewer autenticato e versionato | Superato negli scenari T01–T12 | Conservare log completo e baseline effettiva; consolidare regressioni e verifiche critiche |
| Definizione del flusso supportato e non-obiettivi | Da formalizzare | Approvare ingresso JSON del pilot o eventuale PostgreSQL; individuare sorgente e owner dello schema; esplicitare consegna all'operatore e assenza di invio integrato PEC/SDI |
| Tipi documento, campi obbligatori, limiti input | Proposta documentata, approvazione aperta | Confermare contratto del pilot (proposta TD01 B2B nazionale, FPR12, EUR, RF01) e casi esclusi; definire soglie e comportamento degli input fuori perimetro |
| Regole fiscali e arrotondamenti | Evidenza tecnica parziale | Approvazione del referente fiscale sui casi base, sconti, più aliquote, mezzi centesimi, limiti importi, aliquota zero e casi esclusi; fissare input/output attesi |
| Ruoli e autorizzazioni | Da formalizzare | Identificare responsabile prodotto, owner sorgente/schema, reviewer autorizzati, referente fiscale e responsabili dati/IT; definire accesso per fattura e gestione token |
| Gestione dei dati e conservazione | Aperta | Approvare responsabilità, protezione, retention, cancellazione e presa in carico del processo esterno; documentare criteri e prove richieste prima del pilot |
| Decisione di chiusura M0 | Aperta | Registro con decisore, data, esito e riferimento all'evidenza per ogni scelta |

I dettagli del contratto fiscale sono proposte da far approvare a una persona competente; la validazione XSD non equivale alla conformità fiscale o all'accettazione SdI. Il presente report non introduce nuove regole fiscali né autorizza l'uso di dati reali.

## 7. Backlog operativo prioritario

| ID | Priorità proposta | Attività | Criterio di completamento |
|---|---|---|---|
| A01 | P0 | Formalizzare perimetro, sorgente e responsabili (decisione M0) | Decisione registrata su ingresso, schema/owner, output e assenza invio integrato |
| A02 | P0 | Approvare tipi documento, limiti e calcoli (decisione M0) | Contratto e fixture firmati dal referente competente; esempi verificabili |
| A03 | P0 | Approvare responsabilità, accessi e politica dati (decisione M0) | Regole e titolari responsabili registrati; attività di implementazione assegnate alla roadmap |
| A04 | P1 | Correggere serializzazione `XmlValidationError` (M0-D01) | Test di regressione sul messaggio leggibile, T11 e 12/12 rieseguiti |
| A05 | P1 | Acquisire evidenze riproducibili | SHA commit, versione immagine, log integrale, ID fatture/task, migrazione e audit conservati con dati fittizi |
| A06 | P1 | Test concorrenti su PostgreSQL | Due decisioni incompatibili simultanee sullo stesso hash: una sola decisione coerente, nessuna approvazione indebita; test di retry e revisione concorrente |
| A07 | P1 | Persistenza e riavvio worker | XML e audit ancora consultabili dopo riavvio, oppure errore esplicito senza approvazione se il file non è disponibile; verificare storage durevole e visibilità tra pod |
| A08 | P1 | Integrità dell'output | Alterare o rimuovere un XML di prova; l'approvazione non deve validare un hash diverso da quello registrato; verificare anche la finestra tra lettura e decisione |
| A09 | P1 | Test del deployment API separato e assenza di invio | Verificare API e worker distinti con accesso controllato allo storage; confermare tramite log/task registrati l'assenza di `send_pec` |
| A10 | P1 | Eseguire suite repository e migrazioni | Esiti pytest aggiornati, upgrade/downgrade su DB di test, test PostgreSQL non saltato ove applicabile |
| A11 | P2 | Input DB, se approvato nel perimetro | Test del mapping e della coerenza tra testata/righe, validazione condivisa, credenziali sorgente in sola lettura |

Le priorità tecniche sono proposte dal report. A01–A03 sono decisioni necessarie alla chiusura formale di M0; per A04–A11 concordare se siano gate tecnici immediati o attività delle milestone successive M1/M2/M3. Il piano M0 definisce il contratto e non implica che tutti i controlli debbano essere già implementati nel medesimo incremento.

## 8. Verifiche post-test suggerite

I seguenti comandi sono proposti per la prossima sessione; non se ne possiede l'output in questo verbale.

```bash
kubectl -n fluxura exec deployment/postgres -- \
  psql -U fluxura -d fluxura -c \
  'SELECT invoice_id, status FROM invoice_processing_state ORDER BY updated_at DESC;'

kubectl -n fluxura exec deployment/postgres -- \
  psql -U fluxura -d fluxura -c \
  'SELECT invoice_id, LEFT(output_sha256, 12) AS hash, decision, reviewer_id, reason FROM invoice_output_reviews ORDER BY invoice_id, created_at;'

kubectl -n fluxura exec deployment/postgres -- \
  psql -U fluxura -d fluxura -c 'SELECT version_num FROM alembic_version;'

kubectl -n fluxura logs deployment/fluxura-worker --tail=200
```

In Flower, osservare i task `fluxura.ingest_json`, `fluxura.calculate`, `fluxura.generate_xml`, `fluxura.verify`, `fluxura.ingest_json_revision`. I fallimenti attesi T07 e T11 non costituiscono regressioni; verificare che non siano presenti invii PEC/SDI. Limitare la consultazione dei log e usare solo fatture sintetiche.

## 9. Checklist e conclusioni

- [x] Suite di integrazione del reviewer: 12/12 secondo il riepilogo del runner condiviso.
- [x] Validazione XSD negativa e storico audit: PASS visibili nell'estratto.
- [x] Identità reviewer, hash corrente, rifiuto e nuova versione: asserzioni della suite completata.
- [ ] Acquisire log completo, output SQL e identità effettiva del commit/immagine del deploy.
- [ ] Confermare e correggere M0-D01; rieseguire la regressione.
- [ ] Concordare e realizzare le prove tecniche di concorrenza, integrità, riavvio e deployment separato.
- [ ] Ottenere approvazioni formali del perimetro, delle regole fiscali e delle responsabilità sui dati.
- [ ] Registrare la decisione di chiusura M0 e assegnare le attività residue alle milestone successive.

**Verdetto:** il gate di revisione XML supera il collaudo funzionale eseguito. La milestone M0 resta aperta fino alla formalizzazione delle decisioni e all'accettazione dei gap residui. Non è attestata la prontezza alla produzione, la conformità fiscale complessiva o l'effettiva assenza di task PEC nei log, che non sono stati forniti.

## 10. Evidenze e riferimenti

- Output di terminale Killercoda condiviso dall'operatore il 25/12/2026 (estratto in §5); nessuna riesecuzione indipendente eseguita per redigere questo verbale.
- [Script di collaudo M0](https://chatgpt.com/library?file_id=libfile_28058bd8fc908191b878194322bb5cf6&account_id=personal).
- [Commit di implementazione gate M0](https://github.com/murador/fluxura/commit/8730a296b3f7177820c914ef7c29cdac92e07f25).
- [Servizio di verifica e classe XmlValidationError](https://github.com/murador/fluxura/blob/8730a296b3f7177820c914ef7c29cdac92e07f25/src/fluxura/services/verification.py).
- [Task Celery e workflow](https://github.com/murador/fluxura/blob/8730a296b3f7177820c914ef7c29cdac92e07f25/src/fluxura/pipeline/tasks.py).
- [Test reviewer API](https://github.com/murador/fluxura/blob/8730a296b3f7177820c914ef7c29cdac92e07f25/tests/test_output_review_api.py).
- [Piano M0 originale del 6 dicembre](https://chatgpt.com/library?file_id=libfile_f54c34ec1044819193fb782e10a9f725&account_id=personal).
- [Report storico di ottobre](https://github.com/murador/fluxura/blob/8730a296b3f7177820c914ef7c29cdac92e07f25/docs/archive/MOCK_TEST_RESULTS.md), da mantenere distinto dal collaudo corrente.

**Nota di versionamento:** questo è un nuovo report del collaudo di dicembre. Il resoconto di ottobre rimane storico; non è stato modificato il repository GitHub.
