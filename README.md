# Fluxura

Pipeline distribuita e verificabile per la gestione di alti volumi di fatture elettroniche (FatturaPA).

Per lo stato effettivo del progetto, le decisioni accettate e il punto da cui
riprendere le implementazioni, consulta l'[indice della documentazione](docs/README.md).

## Obiettivo

La pipeline implementata elabora una fattura fino alla revisione umana
dell'output tramite API:

1. **Estrazione**: query su DB e lettura soggetti.
2. **Calcolo**: importi, IVA, sconti e regole fiscali.
3. **Generazione**: XML conforme FatturaPA.
4. **Controllo**: validazione XSD e decisione autenticata del reviewer.

L'invio PEC/SDI è escluso dalla release `1.0.0` proposta. Lo stato `verificata`
si raggiunge solo dopo approvazione dell'XML corrente; il rifiuto richiede una
motivazione e lascia la fattura non verificata.

## Struttura del progetto

```text
fluxura/
├── src/fluxura/
│   ├── domain/                 # Entità e stati di dominio
│   ├── infrastructure/         # Persistenza e repository
│   ├── services/               # Logica per ogni fase della pipeline
│   ├── pipeline/
│   │   ├── tasks.py            # Task Celery per pipeline distribuita
│   │   └── workflows/
│   │       ├── prefect_flow.py # Orchestrazione con Prefect
│   │       └── airflow_dag.py  # DAG opzionale Airflow
│   ├── celery_app.py           # Istanza Celery principale
│   └── config.py               # Configurazione centralizzata
├── docs/
├── tests/
├── celeryconfig.py
├── docker-compose.yml
└── pyproject.toml
```

## Punti di caricamento (ingestion)

L'API Gateway (`fluxura.api.app`) accoda la pipeline su Celery:

- `POST /invoices` – fattura in formato JSON (validata con Pydantic, `fluxura.ingestion.schemas.InvoiceIn`).
- `POST /invoices/{invoice_id}/process` – carica la fattura da Postgres (tabelle `invoices` / `invoice_lines`, vedi `fluxura.ingestion.sources`).
- `GET /invoices/{invoice_id}/output` e `GET/POST /invoices/{invoice_id}/review` – consultazione e decisione di revisione, protette da token Bearer.
- `POST /invoices/{invoice_id}/revisions` – invio di un payload corretto dopo un rifiuto, protetto da token Bearer.

Gli endpoint di ingestione non hanno ancora autenticazione generale; non
esporre l'API a reti condivise. Per avvio e configurazione reviewer consulta
[l'architettura](docs/architecture.md). Programmaticamente:
`dispatch_invoice_pipeline(invoice_id=42)` oppure
`dispatch_invoice_pipeline(payload={...})`.

## Tecnologie chiave

- **Celery + Redis**: esecuzione task asincroni; Redis è il broker predefinito.
- **Prefect / Airflow**: orchestrazioni alternative, non usate dall'API.
- **PostgreSQL**: stato fattura, versioni XML e decisioni reviewer. `inviata` è riservato alla futura conferma di un provider PEC/SDI.

## Quick start

```bash
docker-compose up -d
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

Prima di avviare API e worker, applicare le migrazioni dello stato fattura:

```bash
alembic upgrade head
```

Il comando usa `FLUXURA_DATABASE_URL`, come l'applicazione. Le migrazioni
creano lo stato e l'audit delle revisioni; le tabelle sorgenti `invoices` e
`invoice_lines` restano di proprietà del database di origine.

Avvio worker Celery:

```bash
celery -A fluxura.celery_app:celery_app worker -l info
```

### Popolamento database demo

Per un ambiente temporaneo come Killercoda, dopo l'avvio dei container si puo'
creare lo schema minimo e caricare due fatture inventate:

```bash
docker compose up -d postgres
./scripts/docker/seed_database.sh
```

Lo script e' idempotente e usa il servizio `postgres` del
`docker-compose.yml`. Le fatture demo hanno gli ID `1001` e `1002`; per
verificarle:

```bash
docker compose exec postgres psql -U fluxura -d fluxura \
  -c "SELECT id, numero_fattura FROM invoices ORDER BY id;"
```

Per provare il caricamento dalla sorgente Postgres, configurare l'applicazione
con `FLUXURA_DATABASE_URL=postgresql+psycopg://fluxura:fluxura@localhost:5432/fluxura`
e usare `invoice_id=1001`.

### Troubleshooting: `pkg_resources.VersionConflict` su `vine`

Se all'avvio di Celery compare un errore simile a:

`pkg_resources.VersionConflict: (vine 5.0.0 (...), Requirement.parse('vine<6.0,>=5.1.0'))`

la causa più comune è un **mix tra pacchetti di sistema e pacchetti installati in virtualenv**:

- lo script `/usr/bin/celery` (installato via `apt`) usa `pkg_resources` e cerca dipendenze nei path di sistema;
- la versione di `celery` caricata richiede `vine>=5.1.0`;
- nel path attivo viene trovata `vine==5.0.0` da `/usr/lib/python3/dist-packages`, incompatibile.

Verifiche utili:

```bash
which celery
python -c "import sys; print('\\n'.join(sys.path))"
python -m pip show celery vine
python -m pip check
```

Risoluzione consigliata (isolamento ambiente):

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -U pip setuptools wheel
python -m pip install -e .
python -m celery -A fluxura.celery_app:celery_app worker -l info
```

Note:

- preferire `python -m celery` evita di invocare accidentalmente `/usr/bin/celery`;
- evitare installazioni miste `apt` + `pip` nello stesso interprete Python.

Dispatch pipeline:

```python
from fluxura.pipeline.tasks import dispatch_invoice_pipeline

dispatch_invoice_pipeline(invoice_id=42)
```

## Installazione automatizzata

### Docker

```bash
./scripts/docker/install.sh
```

Script di cleanup:

```bash
./scripts/docker/uninstall.sh
```

### Kubernetes

Prerequisiti: `kubectl` configurato (cluster locale o remoto) e Docker disponibile per build immagine.

```bash
./scripts/k8s/deploy.sh
```

Cleanup ambiente Kubernetes:

```bash
./scripts/k8s/teardown.sh
```

### Killercoda

Per avviare Fluxura in un playground Kubernetes di [Killercoda](https://killercoda.com) (cluster con `kubectl` e Docker già disponibili) usa `scripts/killercoda/start.sh`. Dal terminale del playground:

```bash
curl -fsSL https://raw.githubusercontent.com/murador/fluxura/main/scripts/killercoda/start.sh | bash
```

oppure, con il repo già clonato:

```bash
bash scripts/killercoda/start.sh
```

Lo script:

1. attende che il cluster sia pronto (API server raggiungibile e nodi `Ready`);
2. clona il repository in `~/fluxura` (se non lanciato dal repo);
3. costruisce l'immagine Docker e la importa in containerd (`ctr`), perché `deploy.sh` la carica solo su kind;
4. esegue `scripts/k8s/deploy.sh` e imposta `imagePullPolicy: IfNotPresent` sul worker;
5. attende i rollout e avvia il port-forward di Flower su `0.0.0.0:5555`.

Per aprire Flower usa il menu **Traffic / Ports** di Killercoda sulla porta `5555`. Stato dei pod: `kubectl -n fluxura get pods`.

Variabili opzionali: `REPO_URL`, `BRANCH` (default `main`), `IMAGE_NAME` (default `fluxura:latest`), `WORKDIR` (default `~/fluxura`).
