# Piano di implementazione e roadmap di rilascio

## Scopo

Questo piano definisce un percorso incrementale dalla versione attuale di
Fluxura (`0.1.0` nel `pyproject.toml`) a una prima release utilizzabile in un
ambiente controllato. Organizza il lavoro per priorità, milestone e versioni,
con criteri di uscita verificabili.

La release `1.0.0` qui proposta genera, valida e rende recuperabile un XML
FatturaPA. **Non effettua l'invio PEC/SDI** e non certifica l'assolvimento di
obblighi fiscali: il mittente attuale è uno stub. Un invio reale richiede una
milestone e una release successive, dopo la scelta e la verifica del provider.

Le versioni sono una proposta di roadmap, non release già pubblicate né stime
di calendario. Ogni versione può contenere più sprint; le milestone si
chiudono in base ai criteri indicati, non a una data prefissata.

## Punto di partenza

La repository ha già una pipeline verticale funzionante e diversi elementi
che i documenti precedenti descrivevano come lavori futuri:

- modelli, calcoli e serializzazione decimale con `Decimal`;
- calcolo condiviso tra risultati fiscali e generazione XML;
- validazione XSD locale, senza accesso di rete;
- persistenza transazionale dello stato in PostgreSQL e migrazione Alembic;
- aggiornamento di stato nelle fasi di ingestione, calcolo, generazione e
  verifica, con registrazione degli errori;
- test unitari e alcuni test di persistenza, migrazione e pipeline.

La base non equivale ancora a un prodotto pronto per ambienti produttivi.
Restano, tra l'altro, l'autenticazione generale degli endpoint, API non
distribuita nei manifesti correnti, storage XML locale al worker, assenza di
una cronologia completa dei tentativi e invio PEC/SDI non implementato. Il
gate di revisione output via REST è stato implementato in forma iniziale;
autorizzazioni per soggetto/fattura e deployment sicuro restano da completare.
Le decisioni M0, inclusa la politica monetaria del perimetro, sono state
accettate il 20 dicembre 2026; non sono una certificazione fiscale.

## Priorità

| Priorità | Obiettivo | Motivo / criterio |
| --- | --- | --- |
| **P0 — blocco release** | Definire il perimetro funzionale e fiscale, proteggere gli ingressi, rendere affidabili deploy, dati e output, verificare gli errori end-to-end. | Senza questi elementi non si può dichiarare la release adatta a un pilot operativo. |
| **P1 — pilotabile** | Rendere osservabili e recuperabili le elaborazioni, migliorare operatività e supporto. | Riduce il costo operativo; una versione iniziale limitata può partire con procedure manuali documentate. |
| **P2 — estensione** | Aggiungere invio PEC/SDI, personalizzazioni e scalabilità avanzata. | Dipende da requisiti e provider non ancora definiti; non deve ritardare la prima release limitata. |

### Regole di ordinamento

1. Le decisioni funzionali e fiscali precedono l'automazione.
2. Sicurezza, persistenza e recuperabilità precedono un pilot con dati reali.
3. Si rilascia prima una pipeline verificabile con output scaricabile; non si
   dichiara un invio che non è avvenuto.
4. Ogni milestone include test e documentazione insieme all'implementazione.
5. Nuovi provider, orchestratori o motori di calcolo non entrano nella
   versione iniziale senza un requisito esplicito.

## Milestone e piano di versione

### M0 — Perimetro e criteri fiscali

**Versione:** prerequisito per `0.2.0`  
**Priorità:** P0

**Stato:** decisioni di design accettate il 20 dicembre 2026; nominativi,
verifiche professionali ed evidenze operative richiesti prima del pilot
restano gate di rilascio, non bloccanti per l'implementazione.

**Attività**

- Implementare il pilot con ingresso JSON e ambito TD01 B2B nazionale.
- Registrare sistema sorgente, owner, nominativi e verifiche professionali
  mancanti nel [registro M0](Fluxura-M0-perimetro-e-criteri-fiscali.md) prima
  dell'uso con dati reali.
- Applicare i limiti del contratto approvato e la review interna REST descritta
  in M1/M2.
- Mantenere `1.0.0` senza invio PEC/SDI; un invio integrato resta una milestone
  provider successiva.

**Criteri di uscita**

- Decisioni di perimetro e regole monetarie accettate; evidenze professionali
  e nominativi raccolti prima del pilot operativo.

### M1 — Calcoli e contratti affidabili

**Versione:** `0.2.0`  
**Priorità:** P0

**Attività**

- Confrontare implementazione `Decimal` e arrotondamento con il contratto M0
  accettato; correggere eventuali differenze prima di produrre documenti
  operativi.
- Verificare che input, risultato serializzato tra task e XML mantengano gli
  stessi valori e rifiutino importi fuori dai limiti concordati.
- Formalizzare l'output della generazione: percorso/referenza del documento,
  stato raggiunto e identificativo del task.
- Aggiungere o completare test sui casi di confine approvati: frazioni di
  centesimo, quantità, sconti, più aliquote, input non valido e corrispondenza
  dei totali nell'XML.
- Aggiornare le istruzioni d'uso in base al comportamento effettivamente
  verificato.

**Criteri di uscita**

- Nessuna divergenza non spiegata tra calcolo, riepiloghi e XML.
- Test automatici per regole fiscali concordate e serializzazione Celery.
- Nessun errore viene trasformato in documento apparentemente riuscito.

### M2 — API sicura e ciclo di vita consultabile

**Versione:** `0.3.0`  
**Priorità:** P0

**Attività**

- Proteggere gli endpoint di scrittura e consultazione con autenticazione e
  autorizzazione adeguate al primo ambiente di rilascio; definire i ruoli e
  limitare la visibilità delle fatture al soggetto autorizzato.
- Aggiungere un endpoint di consultazione per stato dell'elaborazione e
  risultato, senza esporre eccezioni interne o informazioni di altri utenti.
- Definire una chiave di idempotenza o una regola equivalente per evitare
  elaborazioni duplicate quando il client ritenta una richiesta.
- Rendere espliciti gli esiti HTTP per input non valido, fattura inesistente,
  richiesta duplicata, errore temporaneo e task accodato.
- Definire la gestione di retry e rielaborazione, inclusi duplicati Celery,
  aggiornamenti tardivi e conservazione della diagnosi precedente.
- Completare il gate di revisione: output autenticato, hash/versione
  obbligatorio, identità reviewer derivata dal token, data e motivazione per
  rifiuto. Il gate iniziale è implementato; integrare autorizzazione per
  soggetto/fattura e gestione utenti nel modello di sicurezza generale.
- Consentire la creazione autenticata di una revisione solo dopo il rifiuto
  dell'hash corrente; rigenerare e sottoporre l'output corretto a una nuova
  decisione.
- Stabilire se la tabella delle decisioni per versione sia sufficiente o se
  serva anche una cronologia completa degli eventi di pipeline.

**Criteri di uscita**

- Richieste non autorizzate respinte e accesso ai dati verificato con test.
- `VERIFICATA` assegnato solo dopo una decisione approvata sulla versione
  corrente; rifiuto motivato persistito e non interpretato come verifica.
- Retry del client non generano documenti o elaborazioni duplicate non volute.
- Un operatore o client può determinare stato e disponibilità del risultato
  senza accedere a Flower o ai log del worker.

### M3 — Deploy ripetibile e dati durevoli

**Versione:** `0.4.0`  
**Priorità:** P0

**Attività**

- Distribuire l'API insieme a worker, broker e PostgreSQL, con controlli di
  readiness/liveness e configurazione esplicita per l'ambiente.
- Applicare migrazioni Alembic tramite un passaggio controllato e ordinato
  prima dell'avvio della nuova versione dei worker.
- Spostare gli XML da filesystem locale del worker a storage durevole e
  accessibile in modo controllato da API e worker. Definire permessi,
  nomenclatura, retention e comportamento in caso di file mancante.
- Fornire gestione dei segreti fuori dal codice e dai manifesti pubblici;
  rimuovere le credenziali dimostrative dai percorsi di deploy destinati a
  un ambiente condiviso.
- Definire backup e prova di ripristino per PostgreSQL e storage documentale.
- Stabilire limiti di risorse, concorrenza worker e retention del backend dei
  risultati Celery.

**Criteri di uscita**

- Un ambiente pulito può essere installato seguendo una procedura ripetibile.
- API e worker raggiungono i servizi necessari e falliscono in modo visibile
  quando una dipendenza non è disponibile.
- XML e stato sopravvivono al riavvio del worker; backup e ripristino sono
  stati provati.
- La migrazione è applicata una volta in modo controllato e non modifica le
  tabelle sorgenti di proprietà esterna.

### M4 — Osservabilità, collaudo e pilot

**Versione:** `0.5.0` (release candidate / pilot controllato)  
**Priorità:** P0, poi P1

**Attività**

- Aggiungere log strutturati con correlazione tra `invoice_id`, task e fase,
  evitando payload fiscali, credenziali e dati personali nei log.
- Configurare metriche e allarmi per code arretrate, fallimenti per fase,
  indisponibilità dei servizi, errori di persistenza e spazio dello storage.
- Eseguire test d'integrazione con PostgreSQL e broker di test, oltre a un
  test di deploy che percorra API → worker → stato → XML → verifica.
- Provare i percorsi negativi: timeout/indisponibilità, XSD non valido,
  duplicati, retry, errore DB e storage non disponibile.
- Scrivere runbook per deploy, rollback applicativo, migrazioni, ripartenza
  dei task, gestione di fatture bloccate e ripristino dei dati.
- Eseguire un pilot con dati sintetici o controllati e raccogliere esiti,
  tempi, problemi operativi e feedback prima di ampliare il perimetro.

**Criteri di uscita**

- Test automatici e smoke test dell'ambiente superati.
- Un errore è individuabile e diagnosticabile tramite ID di correlazione,
  senza accesso ai dati sensibili.
- Operatori hanno una procedura verificata per recuperare un'elaborazione
  fallita senza dichiararla completata.
- Le limitazioni e le responsabilità del pilot sono documentate.

### M5 — Prima release utilizzabile

**Versione:** `1.0.0`  
**Priorità:** P0

**Perimetro proposto**

- Ingestione da almeno una sorgente supportata e documentata.
- Calcolo con regole approvate e verificabili.
- Generazione XML FatturaPA e validazione XSD.
- Revisione interna autenticata: solo una decisione approvata sulla versione
  corrente porta allo stato `VERIFICATA`.
- Stato persistente, endpoint protetti, risultato recuperabile e storage
  durevole.
- Installazione, migrazione, configurazione, backup e procedure operative
  documentati.
- Invio PEC/SDI disabilitato o non esposto come funzione disponibile.

**Gate di rilascio**

- Criteri di uscita da M0–M4 soddisfatti.
- Suite unit, integrazione PostgreSQL, migrazione e smoke test del deploy
  superati nell'ambiente previsto.
- Nessun difetto noto che possa produrre un XML errato senza segnalazione,
  perdere uno stato completato o consentire accesso non autorizzato ai
  documenti.
- Dipendenze e vulnerabilità note valutate secondo la policy del progetto.
- Backup e ripristino provati; procedura di rollback e supporto assegnati.
- Note di rilascio e limitazioni pubblicate; versione e immagine container
  identificabili e immutabili.

**Dichiarazioni escluse da `1.0.0`**

- Invio completato o stato `inviata` senza ricevuta verificabile del provider.
- Certificazione di conformità fiscale o garanzia di idoneità per ogni
  regime/cliente senza validazione funzionale e normativa dedicata.

### M6 — Integrazioni e funzionalità avanzate

**Versione:** da `1.1.0` in avanti  
**Priorità:** P2

Le funzionalità si pianificano singolarmente dopo la release, non come
impegno automatico della `1.1.0`.

- **Invio PEC/SDI reale:** scegliere provider e protocollo, proteggere le
  credenziali, gestire invio idempotente, ricevute, esiti asincroni, retry e
  riconciliazione. Impostare `inviata` solo sulla base di una conferma
  autorevole e conservare i riferimenti di trasmissione.
- **Audit degli eventi:** aggiungere cronologia immutabile delle transizioni,
  tentativi e risultati se richiesta da requisiti operativi o di audit.
- **Strategie di prezzo/quantità:** solo dopo avere definito i casi d'uso,
  il proprietario delle regole, limiti, versione e tracciabilità dei valori
  applicati. Adapter remoti e retry costituiscono un requisito separato.
- **Scalabilità avanzata:** partizionamento delle code, più worker,
  orchestrazione alternativa o storage multi-tenant in base a misure e
  requisiti osservati.

## Backlog prioritario consolidato

### P0 — prima della `1.0.0`

1. Attuare il perimetro M0 accettato e raccogliere le evidenze professionali e
   operative ancora necessarie prima del pilot.
2. Confermare i risultati monetari e la corrispondenza tra XML e calcolo.
3. Completare la protezione generale API/documenti e consultazione
   stato/risultato; le route di review hanno già token Bearer.
4. Rendere espliciti idempotenza, retry e rielaborazione.
5. Aggiungere API al deployment e rendere durevoli database e XML.
6. Automatizzare il rilascio delle migrazioni senza race tra worker.
7. Provare test integrati, deploy, backup/ripristino e percorsi di errore.
8. Documentare runbook, limitazioni e divieto di invio PEC/SDI nella prima
   release.

### P1 — durante il pilot o subito dopo

1. Metriche, allarmi e dashboard operativa oltre al monitoraggio dei task.
2. Cronologia eventi se il supporto richiede ricostruire ogni tentativo.
3. UI o strumenti operatore per consultazione e gestione controllata degli
   errori.
4. Procedure di retention, esportazione e cancellazione dei documenti.

### P2 — dopo avere validato i requisiti

1. Provider PEC/SDI e ciclo completo delle ricevute.
2. Approvazione manuale effettiva.
3. Regole personalizzate di prezzo/quantità o altri adapter fiscali.
4. Adozione di Prefect/Airflow o ottimizzazioni di scala, solo se motivate.

## Dipendenze e decisioni che possono bloccare il piano

| Decisione / dipendenza | Da chi o cosa dipende | Effetto se non risolta |
| --- | --- | --- |
| Regole di arrotondamento e conformità fiscale | Referente funzionale/contabile e requisiti del tracciato | Blocca M1 e l'uso operativo dei documenti. |
| Sorgente e schema delle fatture | Sistema proprietario delle tabelle e referente integrazione | Limita i flussi supportabili e i test realistici. |
| Autenticazione e modello utenti | Responsabile prodotto/ambiente di deploy | Blocca l'esposizione dell'API in ambienti condivisi. |
| Storage e retention degli XML | Requisiti di sicurezza, privacy e operazioni | Blocca il pilot con documenti reali. |
| PEC/SDI e ricevute | Provider, credenziali e requisiti legali/funzionali | Escluso dalla `1.0.0`; necessario per dichiarare l'invio. |
| Identità e autorizzazione reviewer in produzione | Provisioning dei token e assegnazione dei ruoli | Il gate REST esiste; completare provisioning, autorizzazione e controlli pre-pilot. |

## Gestione delle versioni

- Usare versionamento semantico: incrementare `MAJOR` per incompatibilità
  deliberate, `MINOR` per funzionalità compatibili e `PATCH` per correzioni
  compatibili.
- Ogni release deve indicare versione del pacchetto, immagine container,
  revisione delle migrazioni e note sulle modifiche/limitazioni.
- Non sovrascrivere tag o immagini già rilasciati; promuovere lo stesso
  artefatto verificato da test a staging e poi all'ambiente di destinazione.
- Le migrazioni DB sono cambiamenti persistenti: verificare compatibilità
  avanti/indietro e sequenza di deploy; non affidare il rollback applicativo
  al downgrade automatico dei dati.
- Una `0.x` è pre-release e può cambiare interfacce. La `1.0.0` promette
  stabilità solo per le API e i formati documentati.

## Checklist finale per dichiarare pronta la `1.0.0`

- [ ] Requisiti, arrotondamenti e casi fiscali approvati e coperti da test.
- [ ] API e accesso ai file autenticati e autorizzati.
- [ ] Retry client/Celery idempotenti secondo il contratto documentato.
- [ ] Stato consultabile e XML recuperabile dopo il riavvio dei worker.
- [ ] Migrazioni e deploy ripetibili; backup e ripristino provati.
- [ ] Test d'integrazione e smoke test eseguiti nell'ambiente candidato.
- [ ] Log e allarmi utili senza esporre dati sensibili.
- [ ] Runbook, note di rilascio, supporto e rollback disponibili.
- [ ] PEC/SDI non presentato come disponibile; nessuno stato `inviata`
  prodotto senza conferma del provider.

## Documenti di riferimento

- [Indice documentazione](../README.md): stato corrente e punto di ripartenza.
- [`architecture.md`](../architecture.md): architettura e comportamento
  implementato.
- [Perimetro M0 e criteri fiscali](Fluxura-M0-perimetro-e-criteri-fiscali.md):
  decisioni accettate e gate operativi ancora da soddisfare prima del pilot.
