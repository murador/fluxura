# Architettura di Fluxura

## 1. Scopo e stato dell'implementazione

Fluxura è un'applicazione Python organizzata come pipeline asincrona per
acquisire fatture, calcolarne gli importi, produrre XML FatturaPA e sottoporlo
a validazione XSD e revisione umana tramite API REST. Il flusso tecnico è
composto da servizi separati e coordinato da task Celery; FastAPI espone gli
ingressi e il gate di revisione.

Il repository contiene una vertical slice, non un servizio produttivo
completo. Gli stati sono persistiti in PostgreSQL e i calcoli monetari usano
`Decimal`. L'XSD valida solo la forma tecnica: `VERIFICATA` viene assegnato
esclusivamente dopo una decisione approvativa autenticata, legata all'hash
dell'XML. La pipeline termina prima di qualsiasi invio PEC/SDI, non
implementato.

## 2. Vista d'insieme

![Diagramma dell'architettura implementata](architecture_view.png)

```text
Client
  │ HTTP / JSON
  ▼
FastAPI (fluxura.api.app)
  ├─ POST /invoices ───────────► validazione Pydantic
  └─ POST /invoices/{id}/process ► controllo fattura in Postgres
                                      │
                                      ▼
                              Celery broker (Redis predefinito)
                                      │
                                      ▼
                               Worker Celery
                                      │
                 ingestione → calcolo → XML → validazione XSD
                                      │               │
                                      │               ▼
                                      │        revisione pendente
                                      │               │
                                      │       reviewer autenticato
                                      │         via API REST
                                      │          ┌────┴────┐
                                      │          ▼         ▼
                                      │      approva    rifiuta
                                      │          │         │
                                      │          ▼         └─ resta XML_GENERATO
                                      │      VERIFICATA       con motivazione
                    ┌─────────────────┴─────────────────┐
                    ▼                                   ▼
             PostgreSQL sorgente              artifacts/xml (filesystem)
             (testata e righe)                (versioni XML immutabili)
```

Il broker trasporta task e risultati serializzati in JSON. PostgreSQL fornisce
la sorgente opzionale delle fatture e conserva lo stato corrente nella tabella
`invoice_processing_state`; `invoice_output_reviews` conserva esito, identità,
data, motivazione del rifiuto e SHA-256 per ciascuna versione revisionata. I
file XML sono scritti sul filesystem del worker con nome contenente l'hash,
così una decisione non può riferirsi a un file sovrascritto. Perciò
un'installazione con più worker e API deve condividere o rendere persistente
la directory di output.

## 3. Moduli e responsabilità

| Area | Modulo | Responsabilità e relazione con gli altri moduli |
| --- | --- | --- |
| API | `src/fluxura/api/app.py` | Espone gli endpoint FastAPI. Accoda la pipeline e fornisce output XML e decisioni di revisione autenticate tramite Bearer token mappati a identità reviewer configurate lato server. |
| Ingestione | `src/fluxura/ingestion/schemas.py` | Definisce i modelli Pydantic dell'input REST, inclusi vincoli su quantità, aliquota, sconto e presenza di almeno una riga. Converte i dati validati nel modello di dominio. |
| Ingestione | `src/fluxura/ingestion/sources.py` | Definisce il contratto `InvoiceSource` e le implementazioni JSON e PostgreSQL. La sorgente DB legge testata e righe e produce lo stesso `InvoicePayload` utilizzato dal resto del flusso. |
| Dominio | `src/fluxura/domain/models.py` | Definisce `InvoiceLine`, `InvoicePayload`, `InvoiceStatus` e gli esiti di revisione. `to_dict`/`from_dict` rendono il payload trasferibile tra task Celery. |
| Pipeline | `src/fluxura/pipeline/tasks.py` | Contiene i task Celery e compone la catena asincrona. Ogni fase riceve il risultato serializzabile della fase precedente. |
| Servizi | `src/fluxura/services/extraction.py` | Carica la fattura dalla sorgente PostgreSQL; una fattura inesistente produce un errore esplicito, non un payload demo. |
| Servizi | `src/fluxura/services/calculation.py` | Calcola importi con `Decimal`, arrotondamento `ROUND_HALF_UP` al centesimo per riga e per imposta aggregata. Restituisce anche le righe e i riepiloghi consumati dalla generazione XML. |
| Servizi | `src/fluxura/services/xml_generation.py` | Genera il tracciato FPR12 usando le righe e i totali già calcolati, senza ricalcolare le formule; salva il percorso XML. |
| Servizi | `src/fluxura/services/verification.py` | Valida l'XML contro lo schema XSD locale e registra gli errori; non attribuisce da sola `VERIFICATA`. |
| Servizi | `src/fluxura/services/output_review.py` | Registra la versione in attesa, serve l'output corrente e applica decisioni collegate all'hash e all'identità autenticata. |
| Persistenza | `src/fluxura/infrastructure/db.py` | Crea l'engine SQLAlchemy e la factory di sessioni usando la configurazione; costituisce la base per l'accesso al database. |
| Persistenza | `src/fluxura/infrastructure/repository.py` | Salva stato, errori e decisioni/versioni XML in PostgreSQL con transazioni SQLAlchemy e transizioni controllate. |
| Migrazioni | `migrations/` | Versiona lo schema applicativo Alembic, inclusi stato e audit delle revisioni XML. |
| Configurazione | `src/fluxura/config.py`, `src/fluxura/celery_app.py` | Caricano la configurazione runtime e inizializzano Celery con broker, backend e serializzazione JSON. |
| Formati | `src/fluxura/schemas/fatturapa/` | Include gli XSD usati per la validazione offline. Gli hash sono controllati dai test. |

### Contratti principali

- Le sorgenti producono un `InvoicePayload`, indipendentemente dal canale di
  ingresso.
- Il payload serializzato contiene `invoice_id`, anagrafiche, numero, data
  ISO-8601 e righe; questo è il contratto trasferito attraverso Celery.
- Prezzi, quantità, aliquote e sconti sono rappresentati con `Decimal`; i
  decimali attraversano Celery come stringhe per evitare perdita di precisione.
- Il calcolo aggiunge `calcolo`, con valori per riga, riepilogo IVA e totali.
  La generazione XML usa gli stessi valori, evitando una seconda formula.
- Gli importi di riga sono arrotondati al centesimo con `ROUND_HALF_UP`;
  l'imposta viene arrotondata allo stesso modo dopo l'aggregazione per aliquota.
  La regola è la scelta approvata per il perimetro M0, ma non costituisce una
  certificazione fiscale per perimetri diversi.
- Ogni output XML è immutabile e identificato dal suo SHA-256. La revisione
  deve inviare l'hash letto dall'header `ETag`; una versione obsoleta non può
  essere approvata.
- Tra task Celery si passano dizionari JSON o stringhe (ad esempio il percorso
  dell'XML), non sessioni DB o oggetti non serializzabili.

## 4. Flusso end-to-end implementato

### 4.1 Ingresso e selezione della sorgente

1. `POST /invoices` riceve JSON. FastAPI/Pydantic valida il corpo e l'API
   passa il payload serializzato a Celery.
2. `POST /invoices/{invoice_id}/process` verifica prima che la fattura e le
   sue righe siano leggibili da PostgreSQL; se non esistono restituisce 404.
   In seguito accoda il solo identificativo. Il task di ingestione carica
   nuovamente la fattura dal database.
3. `dispatch_invoice_pipeline` richiede esattamente una sorgente: `invoice_id`
   oppure `payload`. Se ne seleziona il task di ingestione corrispondente e
   pubblica la catena in modo asincrono.

### 4.2 Elaborazione

La catena Celery principale è:

```text
ingest_db / ingest_json
  → calculation
  → generate_xml
  → verify (XSD e registrazione della revisione pendente)
```

La revisione umana avviene successivamente tramite API REST, fuori dalla
catena Celery.

- **Ingestione**: produce il payload di dominio. La sorgente JSON applica la
  validazione Pydantic; la sorgente PostgreSQL legge testata e righe dalle
  tabelle `invoices` e `invoice_lines`.
- **Calcolo**: calcola con `Decimal` il totale netto di ogni riga applicando
  sconto e quantità, quindi lo arrotonda a due decimali. Aggrega le righe per
  aliquota e arrotonda a due decimali l'imposta di ciascun riepilogo.
- **Generazione**: costruisce l'XML FatturaPA FPR12, lo scrive come
  `fattura_<invoice_id>_<sha256>.xml` sotto `FLUXURA_INVOICE_OUTPUT_DIR` e
  restituisce il percorso.
- **Verifica**: carica lo schema XSD locale con parsing senza rete e rifiuta
  documenti malformati, non conformi o con DTD. Se la validazione fallisce,
  solleva un errore. Se riesce, registra la versione come `in_attesa` e la
  catena Celery termina; non assegna `VERIFICATA`.
- **Revisione**: un reviewer autenticato recupera lo XML e il suo `ETag` con
  `GET /invoices/{id}/output`, consulta l'esito con
  `GET /invoices/{id}/review` e invia `POST /invoices/{id}/review` con hash e
  decisione. Solo `approvata` transiziona a `VERIFICATA`; `rifiutata` richiede
  una motivazione e mantiene `XML_GENERATO`. Dopo un rifiuto, `POST
  /invoices/{id}/revisions` accetta il payload corretto e riavvia la pipeline
  solo se l'hash rifiutato è ancora la versione corrente.
- **Trasmissione**: PEC/SDI non fa parte della pipeline né della release
  `1.0.0`; nessun task imposta `INVIATA`.

## 5. Stato e persistenza

`InvoiceStatus` modella le fasi `estratta`, `calcolata`, `xml_generato`,
`verificata`, `errore_validazione`, `inviata` ed `errore`. `InvoiceRepository`
salva stato corrente, ultimo errore, date e percorso XML in
`invoice_processing_state`. Ogni aggiornamento usa una transazione e stati
condivisi tra worker. Le transizioni valide sono controllate e le fasi fallite
registrano l'errore; se anche la persistenza dell'errore fallisce, entrambe le
eccezioni vengono propagate.

`invoice_output_reviews` registra ciascuna versione XML con SHA-256, stato di
revisione, reviewer, timestamp ed eventuale motivazione. I task tecnici
registrano `estratta`, `calcolata` e `xml_generato`; la validazione XSD crea
una revisione `in_attesa`. Solo `decide_output_review` può assegnare
`verificata`, mentre il rifiuto resta consultabile senza cambiare
`xml_generato`. Il repository impedisce l'assegnazione generica di
`VERIFICATA` e transizioni duplicate o riferite a una versione superata.

Lo schema è gestito da Alembic: eseguire `alembic upgrade head` con
`FLUXURA_DATABASE_URL` configurata prima di avviare i worker. La migrazione non
crea né modifica le tabelle sorgenti `invoices` e `invoice_lines`. Lo storico
delle decisioni di revisione è mantenuto per versione XML; non è implementata
una cronologia completa dei tentativi di pipeline.

## 6. Orchestrazione e infrastruttura

### Celery (percorso integrato)

`celery_app.py` legge le URL da `FLUXURA_CELERY_BROKER_URL` e
`FLUXURA_CELERY_RESULT_BACKEND`, accetta solo JSON e configura il fuso
`Europe/Rome`. L'API usa direttamente `dispatch_invoice_pipeline`; i task
vengono eseguiti dai worker. Redis è il broker e il backend predefinito.
La catena termina con la validazione XSD e la registrazione della revisione
pendente; la decisione umana avviene successivamente via API, fuori dalla
catena asincrona.

RabbitMQ è predisposto nei file Docker Compose e Kubernetes, ma non è il broker
selezionato dalla configurazione fornita. Flower è predisposto per osservare i
task Celery.

### Prefect e Airflow (alternative)

`pipeline/workflows/prefect_flow.py` e `pipeline/workflows/airflow_dag.py`
rappresentano definizioni alternative delle fasi, non vengono invocate
dall'API e non fanno parte della catena Celery primaria. Riutilizzano i servizi.
Airflow richiede inoltre un ambiente con il pacchetto Airflow,
che non è incluso tra le dipendenze dichiarate in `pyproject.toml`.

### Esecuzione containerizzata

- `docker-compose.yml` avvia PostgreSQL, Redis, RabbitMQ e Flower; non dichiara
  un servizio API o un worker applicativo.
- Il `Dockerfile` costruisce l'immagine applicativa e avvia un worker Celery.
- I manifesti Kubernetes forniscono PostgreSQL, Redis, RabbitMQ, Flower e un
  worker. Non è definito un Deployment dell'API. Il worker usa Redis tramite
  ConfigMap.
- I manifesti mostrati non configurano persistenza durevole per PostgreSQL o
  condivisione persistente della directory degli XML.

## 7. Configurazione ed esecuzione

Le impostazioni sono lette da variabili d'ambiente con prefisso `FLUXURA_` e,
in sviluppo, dal file `.env`:

| Variabile | Uso |
| --- | --- |
| `FLUXURA_DATABASE_URL` | Connessione SQLAlchemy/PostgreSQL. |
| `FLUXURA_CELERY_BROKER_URL` | Broker Celery (Redis predefinito). |
| `FLUXURA_CELERY_RESULT_BACKEND` | Backend dei risultati Celery. |
| `FLUXURA_INVOICE_OUTPUT_DIR` | Directory in cui salvare gli XML. |
| `FLUXURA_XSD_PATH` | XSD alternativo; se vuoto si usa quello incluso nel pacchetto. |
| `FLUXURA_REVIEWER_TOKENS` | Oggetto JSON `{token: reviewer_id}`; token distinti configurati come secret per autenticare i reviewer. |

Avvio locale dell'API e del worker:

```bash
uvicorn fluxura.api.app:app
celery -A fluxura.celery_app:celery_app worker -l info
```

Esempio di configurazione locale (usare secret reali solo tramite il gestore
segreti dell'ambiente):

```powershell
$env:FLUXURA_REVIEWER_TOKENS = '{"<token-generato>":"reviewer-01"}'
```

Le route di review e download XML rifiutano l'accesso se il token non è valido
o se non è configurato alcun reviewer. Gli endpoint di ingestione non sono
ancora autenticati: non esporre l'API a reti condivise fino al completamento
dell'autenticazione e autorizzazione generale previste dalla roadmap.

La disponibilità dell'API presuppone che sia eseguita separatamente dal
worker e che PostgreSQL/Redis siano raggiungibili secondo la configurazione.

## Test su killercoda o altrove

In un ambiente temporaneo potrebbe essere necessario autenticarsi al registry
Docker prima del deploy:

```bash
docker login
```

Clonare il repository e avviare il deploy usando l'immagine `v1.1.0`:

```bash
git clone https://github.com/murador/fluxura.git
cd fluxura
DOCKER_USERNAME=glutters IMAGE_TAG=v1.1.0 ./scripts/docker/build-and-deploy.sh --deploy-only
```

## 8. Verifica automatizzata

La suite in `tests/` copre la validazione e conversione dei dati in ingresso,
gli endpoint API di ingestione e review, l'autenticazione reviewer, la
persistenza delle decisioni per versione, la lettura della sorgente SQLAlchemy,
il calcolo decimale, la generazione XML e la validazione XSD, inclusi documenti
non validi e DTD. Verifica inoltre migrazioni e persistenza tra sessioni
SQLite; un test PostgreSQL opzionale usa `FLUXURA_TEST_DATABASE_URL`. La suite
non attesta l'integrazione con un provider PEC o un deployment distribuito
completo.

## 9. Aspetti operativi e sicurezza da completare

- Solo le route di output/review sono protette da token Bearer reviewer; gli
  endpoint di ingestione non hanno ancora autenticazione/autorizzazione
  generale. Non esporre l'API a reti condivise.
- La decisione reviewer è registrata con identità configurata, timestamp,
  esito, motivazione del rifiuto e SHA-256 dell'output. Non equivale a una
  certificazione fiscale. L'invio PEC/SDI è escluso e non viene eseguito.
- Gli XML devono essere collocati su storage condiviso e protetto quando i
  worker sono distribuiti.
- Credenziali, segreti e policy di rete devono essere gestiti con strumenti
  specifici dell'ambiente; i valori d'esempio nei manifesti non sono una
  configurazione di produzione.
