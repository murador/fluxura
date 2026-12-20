# [Storico] Piano delle modifiche ad alta priorità

> Il piano iniziale qui sotto è stato superato: i calcoli `Decimal` e la
> persistenza dello stato descritti come lavori futuri sono già implementati.
> Il resoconto delle scelte è conservato come riferimento storico. Per la
> situazione attuale vedere [l'architettura](../architecture.md) e per i
> prossimi interventi la [roadmap](../plans/piano_implementazione_release.md).

Questo documento descrive esclusivamente gli interventi della **priorità 1**:

1. rendere precisi e coerenti i calcoli monetari;
2. rendere persistenti gli stati e gli errori delle fatture.

L'obiettivo è sostituire i comportamenti dimostrativi attuali con una base
affidabile e verificabile, senza includere in questo piano le altre priorità
del progetto, come autenticazione, deployment o invio PEC reale.

## 1. Calcoli monetari affidabili

### Situazione attuale

`InvoiceLine` e lo schema d'ingresso rappresentano quantità, prezzi e aliquote
come `float`. Il servizio di calcolo accumula imponibile e IVA in virgola
mobile e arrotonda i totali alla fine. La generazione XML converte invece i
valori in `Decimal` e arrotonda il totale di ciascuna riga. I due percorsi
possono quindi produrre risultati diversi per importi con frazioni di centesimo.

### Modifiche da fare

1. **Definire e documentare la politica di arrotondamento**
   - Stabilire quando arrotondare gli importi di riga, le basi imponibili per
     aliquota, l'IVA e il totale documento.
   - Verificare che la politica sia coerente con il tracciato FatturaPA e con
     i requisiti contabili del progetto.
   - Usare la stessa politica nel calcolo e nella generazione XML.

2. **Adottare `Decimal` per gli importi**
   - Aggiornare i modelli e la validazione d'ingresso affinché i valori
     monetari non vengano convertiti prematuramente in `float`.
   - Costruire i valori decimali da stringhe o da rappresentazioni decimali
     affidabili, evitando conversioni dirette da numeri binari in virgola
     mobile.
   - Applicare una modalità di arrotondamento esplicita e una quantizzazione
     centralizzata alla precisione richiesta.
   - Conservare la compatibilità della serializzazione JSON tra i task Celery,
     convertendo i decimali in stringhe o in un formato concordato e
     ricostruendoli in modo controllato.

3. **Allineare calcolo e XML**
   - Riutilizzare le stesse regole per sconti, quantità, imponibile e IVA in
     tutte le fasi.
   - Evitare che la generazione XML ricalcoli importi con criteri diversi
     rispetto al servizio di calcolo; il dato usato nel documento deve
     corrispondere al risultato verificato dalla pipeline.
   - Mantenere invariato il formato richiesto dai campi XML e validare il
     documento con gli XSD inclusi nel progetto.

4. **Ampliare i test**
   - Aggiungere casi con prezzi e quantità che producono frazioni di centesimo,
     sconti, più aliquote IVA e valori ai limiti di arrotondamento.
   - Verificare esplicitamente imponibile, IVA e totale, non soltanto la
     validità XSD.
   - Verificare che i totali calcolati coincidano con quelli rappresentati
     nell'XML.
   - Aggiungere test di serializzazione e deserializzazione dei valori
     decimali attraverso il formato usato dai task Celery.

### Criteri di completamento

- I risultati monetari non dipendono da artefatti della virgola mobile.
- Calcolo e generazione XML condividono una politica di arrotondamento
  documentata e producono importi coerenti.
- I test coprono i casi limite concordati e continuano a validare l'XML contro
  lo schema FatturaPA incluso.

## 2. Persistenza dello stato della fattura

### Situazione attuale

`InvoiceRepository` mantiene stato ed errori in un dizionario in memoria e
restituisce dati dimostrativi se la fattura non è presente. Le fasi della
pipeline istanziano repository distinti; pertanto lo stato non è condiviso in
modo affidabile tra processi o worker e si perde al riavvio. È presente un
bootstrap SQLAlchemy, ma non una persistenza transazionale dello stato né un
sistema di migrazioni.

### Modifiche da fare

1. **Definire il modello persistente del ciclo di vita**
   - Stabilire quali informazioni memorizzare per ogni fattura: identificativo,
     stato corrente, eventuale errore, date di creazione e aggiornamento e
     riferimento all'XML generato.
   - Definire vincoli e indici appropriati, compresa l'unicità
     dell'identificativo fattura.
   - Decidere come registrare gli errori e i tentativi in modo da poter
     ricostruire l'esito delle singole fasi senza conservare dati non
     necessari.

2. **Aggiungere migrazioni del database**
   - Introdurre uno strumento di migrazione compatibile con SQLAlchemy.
   - Creare una migrazione iniziale per le tabelle dello stato e applicarla in
     modo ripetibile negli ambienti di sviluppo e test.
   - Documentare come applicare le migrazioni e come portare il database a una
     versione precedente, se supportato.

3. **Sostituire il repository in memoria**
   - Implementare le operazioni di lettura e aggiornamento dello stato usando
     sessioni SQLAlchemy e transazioni.
   - Rimuovere il fallback dimostrativo dal percorso operativo: una fattura
     assente deve produrre un errore esplicito, non un payload inventato.
   - Definire la gestione delle sessioni e la chiusura delle risorse in modo
     sicuro anche quando un'operazione fallisce.
   - Mantenere un'interfaccia repository chiara, così servizi e task non
     dipendano direttamente dai dettagli SQLAlchemy.

4. **Collegare la persistenza a tutte le fasi**
   - Aggiornare i punti della pipeline che registrano estrazione, calcolo,
     generazione XML, verifica, invio ed errori affinché usino il repository
     persistente.
   - Registrare gli errori con un messaggio diagnostico utile, evitando che un
     aggiornamento fallito venga ignorato o presentato come successo.
   - Assicurare che lo stato osservato da un worker sia visibile agli altri
     worker e resti disponibile dopo il riavvio dell'applicazione.
   - Definire transizioni di stato valide e il comportamento per retry e
     rielaborazioni, così che un nuovo tentativo non cancelli informazioni
     utili o lasci la fattura in uno stato incoerente.

5. **Verificare il comportamento con test**
   - Aggiungere test del repository per creazione, lettura, aggiornamento,
     gestione errori e fattura inesistente.
   - Verificare la persistenza dopo la chiusura e riapertura di una sessione.
   - Aggiungere test d'integrazione con PostgreSQL per migrazioni,
     transazioni e aggiornamenti eseguiti da sessioni distinte.
   - Verificare che i task della pipeline aggiornino gli stati attesi e che un
     errore non venga registrato come completamento riuscito.

### Criteri di completamento

- Lo stato della fattura è conservato in PostgreSQL e condiviso tra processi e
  worker.
- Migrazioni ripetibili creano lo schema necessario senza dipendere dagli
  script di seed dimostrativi.
- Le fasi della pipeline usano il repository persistente e segnalano
  esplicitamente gli errori di persistenza.
- Test unitari e d'integrazione verificano gli aggiornamenti di stato, la
  gestione degli errori e la persistenza tra sessioni.

## Sequenza consigliata

1. Concordare e documentare la politica di arrotondamento.
2. Aggiornare i tipi monetari e i test di calcolo/serializzazione/XML.
3. Definire schema persistente e migrazioni per lo stato.
4. Implementare il repository transazionale e collegarlo a tutte le fasi.
5. Eseguire i test unitari e d'integrazione e aggiornare la documentazione
   architetturale in base al comportamento effettivamente realizzato.

## Scelte implementate

Le scelte seguenti descrivono il comportamento implementato nel commit
`b9cf5c6` («implementate modifiche ad alta priorità»). L'elenco dei file è
riferito a quel commit e distingue i file modificati da quelli aggiunti.

### File modificati

- **Container e dipendenze:** `Dockerfile` include nell'immagine Alembic e i
  file di migrazione; `pyproject.toml` dichiara Alembic e le dipendenze
  SQLAlchemy necessarie.
- **Documentazione:** `README.md` descrive migrazioni e avvio; questo
  documento riassume le scelte; `docs/architecture.md` aggiorna architettura e
  limiti effettivamente implementati.
- **Dominio e persistenza:** `src/fluxura/domain/models.py` usa `Decimal` per i
  valori di riga e serializza i decimali come stringhe; `src/fluxura/infrastructure/db.py`
  prepara engine e factory delle sessioni; `src/fluxura/infrastructure/repository.py`
  sostituisce la persistenza in memoria con quella SQLAlchemy.
- **Ingresso e pipeline:** `src/fluxura/ingestion/schemas.py` e
  `src/fluxura/ingestion/sources.py` validano e costruiscono i payload decimali;
  `src/fluxura/pipeline/tasks.py` collega le fasi alla persistenza degli stati
  e degli errori.
- **Servizi:** `src/fluxura/services/calculation.py` applica le regole
  monetarie; `src/fluxura/services/extraction.py` gestisce l'estrazione senza
  dati dimostrativi di fallback; `src/fluxura/services/xml_generation.py`
  riusa i valori calcolati; `src/fluxura/services/verification.py` registra
  esito ed errori XSD; `src/fluxura/services/pec_sender.py` non dichiara
  l'invio completato quando il mittente è ancora uno stub.
- **Test aggiornati:** `tests/test_pipeline_xml.py` e
  `tests/test_verification.py` coprono il comportamento aggiornato di XML e
  verifica.

### File aggiunti

- **Migrazioni:** `alembic.ini`, `migrations/env.py`,
  `migrations/script.py.mako` e
  `migrations/versions/0001_invoice_processing_state.py` configurano Alembic
  e la migrazione iniziale.
- **Regole monetarie condivise:** `src/fluxura/domain/money.py` centralizza
  conversione, validazione, formattazione e arrotondamento dei decimali.
- **Test:** `tests/test_calculation.py`, `tests/test_migrations.py`,
  `tests/test_repository.py` e `tests/test_task_failures.py` verificano
  calcoli, migrazioni, persistenza e propagazione degli errori.

**File cancellati:** nessuno.

### Perché sono state fatte queste scelte

1. **`Decimal` e serializzazione testuale.** Prezzi, quantità, sconti e
   aliquote sono dati decimali, non misure approssimate: l'aritmetica binaria
   dei `float` può introdurre frazioni spurie e risultati diversi al momento
   dell'arrotondamento. La conversione attraverso la rappresentazione testuale,
   il rifiuto di valori non finiti e le stringhe ai confini JSON/Celery
   conservano i decimali senza dipendere dalla serializzazione di oggetti
   `Decimal`.
2. **Arrotondamento esplicito e calcolo unico.** Ogni importo di riga è
   quantizzato a due decimali con `ROUND_HALF_UP`; le righe sono poi aggregate
   per aliquota e l'imposta di ciascun gruppo è arrotondata allo stesso modo.
   Il calcolo produce i valori usati dalla generazione XML, che non applica
   una seconda formula: così i totali verificati e quelli scritti nel documento
   non divergono per una diversa politica di arrotondamento. La scelta tecnica
   va comunque approvata rispetto alle regole contabili applicabili
   all'installazione.
3. **Convalida prima della produzione dell'XML.** Il servizio controlla
   quantità e prezzo e verifica i limiti di scala decimale previsti per i campi
   XML. Quantità e prezzo mantengono i decimali ammessi dal tracciato; gli
   importi monetari sono formattati a due decimali. Questo rende esplicito
   l'errore prima di dichiarare la fattura calcolata o generare un documento
   non rappresentabile.
4. **Stato applicativo separato dalle fatture sorgenti.** La migrazione crea
   soltanto `invoice_processing_state`, con l'ID fattura come chiave primaria,
   stato vincolato, ultimo errore, percorso XML e date di creazione e modifica.
   L'indice sullo stato facilita la ricerca per fase. Non modificare le
   tabelle `invoices` e `invoice_lines` evita che questa applicazione assuma
   la proprietà dello schema gestito dal sistema sorgente.
5. **Sessioni brevi, transazioni e transizioni controllate.** Ogni lettura o
   aggiornamento apre una sessione indipendente; le modifiche sono
   transazionali e gli aggiornamenti concorrenti sono coordinati sul record.
   Le transizioni valide bloccano regressioni tardive, consentono retry
   idempotenti e permettono di ripartire dagli stati di errore. Un conflitto
   durante la creazione concorrente viene ritentato una volta. Una fattura
   sorgente assente non viene sostituita con dati inventati.
6. **Diagnostica esplicita e stato PEC realistico.** Le fasi registrano gli
   errori; se fallisce anche la scrittura dell'errore, vengono propagate
   entrambe le cause invece di segnalare un falso successo. Lo stato `INVIATA`
   è riservato alla conferma di un provider: l'attuale mittente PEC è uno stub
   e non effettua una trasmissione.
7. **Migrazione reversibile e verificabile.** Alembic versiona lo schema e
   permette di applicare `upgrade head` in modo ripetibile. Il downgrade
   iniziale rimuove soltanto la tabella di stato e il relativo indice; i test
   verificano che le tabelle sorgenti non siano create o eliminate da questa
   migrazione. Non è prevista una cronologia completa di eventi o tentativi:
   viene salvato lo stato corrente e l'ultimo errore.

### Passi necessari per il deploy

L'immagine contiene Alembic, la configurazione e le migrazioni, ma il comando
predefinito del container avvia soltanto il worker Celery. Anche
`scripts/k8s/deploy.sh` applica i manifest Kubernetes senza eseguire
`alembic upgrade head`. Di conseguenza la migrazione va applicata
esplicitamente, una volta per database, dopo che PostgreSQL è pronto e prima
di inviare fatture ai worker:

```bash
alembic upgrade head
```

Il comando deve essere eseguito con `FLUXURA_DATABASE_URL` impostata
sull'istanza corretta; Alembic legge la stessa variabile usata
dall'applicazione. In locale, usare l'ambiente Python in cui sono installate
le dipendenze del progetto e assicurarsi che PostgreSQL sia già avviato.

#### Killercoda

`scripts/killercoda/start.sh` clona/aggiorna il repository, attende il cluster,
costruisce e importa l'immagine in containerd, applica i manifest, attende i
rollout e avvia il port-forward di Flower. Non applica la migrazione Alembic
né carica fatture demo. Dopo lo script, attendere che PostgreSQL sia pronto,
poi eseguire la migrazione nell'ambiente del worker: il pod eredita da
`fluxura-config` la `FLUXURA_DATABASE_URL` corretta per il servizio PostgreSQL
del namespace.

```bash
bash scripts/killercoda/start.sh
kubectl -n fluxura rollout status deployment/postgres --timeout=180s
for i in $(seq 1 60); do
  kubectl -n fluxura exec deployment/postgres -- pg_isready -U fluxura -d fluxura \
    && break
  sleep 2
done
kubectl -n fluxura exec deployment/postgres -- pg_isready -U fluxura -d fluxura
kubectl -n fluxura exec deployment/fluxura-worker -- alembic upgrade head
```

Controllare l'esito del comando Alembic: deve terminare con codice zero. Per
verificare la tabella e la versione applicata:

```bash
kubectl -n fluxura exec deployment/postgres -- \
  psql -U fluxura -d fluxura -c '\dt'
kubectl -n fluxura exec deployment/postgres -- \
  psql -U fluxura -d fluxura -c 'SELECT version_num FROM alembic_version;'
```

Eseguire questa migrazione anche dopo ogni aggiornamento che introduce nuove
migrazioni, prima di mettere in elaborazione le fatture interessate. Per
ambienti di produzione è preferibile un Job Kubernetes dedicato e ordinato
prima dell'aggiornamento dei worker; il comando `kubectl exec` sopra è una
procedura manuale adatta al playground, non una strategia di rilascio
concorrenziale.

La migrazione crea solo la tabella di stato: **non** crea `invoices` né
`invoice_lines` e non inserisce fatture. Per usare il percorso di ingestione
PostgreSQL servono quindi anche lo schema e i dati sorgente. Lo script
`scripts/docker/seed_database.sh` opera sul PostgreSQL di Docker Compose e
non popola automaticamente il PostgreSQL del cluster Killercoda; in quel
contesto schema e dati vanno predisposti separatamente. Inoltre i manifest
attuali non espongono un Deployment dell'API: l'avvio del worker e Flower da
solo non pubblica l'endpoint REST.

Infine, il PostgreSQL del playground e i file XML nel filesystem del worker
non sono configurati con storage persistente/condiviso nei manifest attuali.
Killercoda è quindi adatto a prove temporanee, non alla conservazione dei dati
o a un deploy produttivo.
