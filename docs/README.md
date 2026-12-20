# Documentazione Fluxura

Questa pagina è il punto di partenza per orientarsi nello stato del progetto,
nelle decisioni di design e nel lavoro da riprendere. Le proposte M0 sono
state accettate; per il comportamento effettivamente implementato fa fede
l'architettura.

## Stato in breve

Fluxura ha una pipeline verticale funzionante: ingresso JSON o PostgreSQL,
task Celery, calcolo monetario con `Decimal`, generazione XML e validazione
XSD, con stato ed errori persistiti in PostgreSQL. È una base tecnica, non
una release pronta per dati o uso produttivo.

Restano limiti importanti: l'autenticazione è disponibile solo sulle route di
review, i manifesti Kubernetes non distribuiscono l'API, gli XML sono su
filesystem locale e l'invio PEC/SDI non è implementato. `VERIFICATA` attesta
una decisione reviewer registrata per una versione XML, non una certificazione
fiscale; `INVIATA` non è prova di trasmissione.

## Da dove ripartire

1. **M0 è accettato.** Applicare il contratto approvato, completando i controlli
   di implementazione e raccogliendo le evidenze professionali e operative
   richieste prima del pilot con dati reali.
2. **Riprendere da M1:** implementare i limiti input approvati e completare i
   test monetari e XML. La politica accettata non va cambiata per supposizione.
3. **Proseguire con M2–M4 nell'ordine della roadmap:** completare sicurezza
   generale e consultazione API, idempotenza e retry; deploy e storage durevoli;
   poi osservabilità, collaudo e procedure operative.
4. **Tenere le estensioni fuori dal primo traguardo** finché non c'è un
   requisito approvato: PEC/SDI reale, strategie personalizzate di
   prezzo/quantità e orchestratori alternativi restano successive. La review
   umana via REST è invece parte del perimetro approvato.

## Mappa dei documenti

| Documento | A cosa serve | Autorità |
| --- | --- | --- |
| [Architettura](architecture.md) | Moduli, flusso implementato, persistenza, configurazione e limiti attuali. | Riferimento per capire il codice presente. |
| [Perimetro M0 e criteri fiscali](plans/Fluxura-M0-perimetro-e-criteri-fiscali.md) | Perimetro, contratto minimo, casi fiscali e registro di accettazione. | Specifica di design approvata; i gate operativi pre-pilot restano esplicitati. |
| [Roadmap di implementazione](plans/piano_implementazione_release.md) | Milestone, priorità, dipendenze e criteri di uscita dalla versione attuale alla 1.0.0. | Riferimento per ordinare il lavoro futuro. |
| [Archivio](archive/README.md) | Documenti mantenuti per contesto storico e spiegazione delle decisioni già realizzate. | Non normativo; non usarlo come descrizione dello stato corrente. |

## Decisioni di design: cosa è deciso e cosa no

**Implementato nel codice:** `Decimal` per i valori monetari, calcolo
riutilizzato nella generazione XML, stato corrente transazionale con Alembic
e validazione XSD locale. Sono scelte tecniche esistenti, ma non costituiscono
da sole approvazione fiscale o idoneità alla produzione. Per i dettagli e le
eccezioni vedere [Architettura](architecture.md).

**Accettato in M0:** ingresso JSON per il pilot, perimetro TD01 B2B, regole
monetarie definite, review interna REST con token reviewer e `1.0.0` senza
invio PEC/SDI. Ruoli nominativi, verifiche fiscali formali, autenticazione
generale e messa in sicurezza del deploy restano da completare prima dell'uso
con dati reali. Il [documento M0](plans/Fluxura-M0-perimetro-e-criteri-fiscali.md)
registra decisioni e gate.

**Da decidere o implementare nelle milestone successive:** autenticazione e
autorizzazione, idempotenza e semantica dei retry, consultazione di stato e
risultato, storage XML durevole e condiviso, deployment API, osservabilità e
runbook. Non confondere gli stub e le predisposizioni infrastrutturali con
funzionalità operative.

## Regole di lettura

- Se un documento storico contraddice il codice o l'architettura attuale,
  seguire il codice e [l'architettura](architecture.md); segnalare eventuali
  discrepanze prima di implementare.
- Se un gate pre-pilot richiede nominativi o evidenze professionali non
  registrati nel documento M0, trattarlo come ancora aperto.
- Aggiornare architettura e roadmap insieme alle modifiche che cambiano
  comportamento o criteri di uscita.
