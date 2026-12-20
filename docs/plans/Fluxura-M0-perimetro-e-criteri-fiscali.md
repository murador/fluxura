# Fluxura M0 — Perimetro e criteri fiscali

6 dicembre 2026 · P0 · Prerequisito per `0.2.0` · **Decisioni accettate il 20 dicembre 2026**

Verifica tecnica della baseline Fluxura `0.1.0`, commit
[487b815](https://github.com/murador/fluxura/tree/487b815ad150bb38aab2ab31d74babe20e8e1f65).
Il richiedente ha accettato tutte le proposte M0 il 20 dicembre 2026:
«sono state accettate tutte le proposte del M0». Questa accettazione chiude
le decisioni di perimetro e design, ma non costituisce certificazione fiscale
né prova che i ruoli operativi siano già stati nominati.

## 1. Sorgente e perimetro di rilascio

| Tema | Evidenza sulla baseline | Decisione accettata |
| --- | --- | --- |
| Ingresso JSON | `POST /invoices` valida via Pydantic e accoda. Il payload, incluse anagrafiche e righe, passa in Celery. | JSON come unico ingresso del pilot, alimentato da un esportatore autorizzato dell'applicativo di fatturazione. Registrare nome del sistema, referente e versione del contratto. |
| Lettura PostgreSQL | `POST /invoices/{invoice_id}/process` legge `invoices` e `invoice_lines`. API e worker leggono in momenti distinti. L'adattatore costruisce il payload senza applicare lo stesso schema Pydantic. Lo schema demo e il seed sono documentati. Alembic gestisce solo `invoice_processing_state`. | PostgreSQL per lo stato Fluxura. Abilitare l'ingresso PostgreSQL solo dopo identificazione di sistema, schema e owner reali, approvazione del mapping, credenziale sorgente in sola lettura, lettura coerente testata e validazione condivisa. |
| Output | Nella baseline, l'XML è locale e la verifica XSD assegna direttamente `VERIFICATA`; non c'è controllo funzionale nel prodotto. | Il controllo funzionale avviene dentro Fluxura tramite REST. Dopo XSD l'output resta `XML_GENERATO` e in attesa; il reviewer recupera l'XML e approva o rifiuta la versione identificata da SHA-256. L'identità deriva da un Bearer token configurato lato server; un rifiuto richiede motivazione e resta non verificato. Solo l'approvazione porta a `VERIFICATA`. Dopo il rifiuto, `POST /invoices/{id}/revisions` accetta una nuova versione JSON, solo se l'hash rifiutato è ancora corrente e con token reviewer. |
| Trasmissione | La baseline invoca `send_pec`, ma lo stub non trasmette e non assegna `INVIATA`. | **`1.0.0` senza invio PEC/SDI da Fluxura.** La pipeline termina dopo la validazione XSD e la registrazione della revisione pendente; la trasmissione resta nel processo esterno autorizzato. Un invio integrato richiederà una milestone successiva con provider, ricevute, scarti, retry idempotenti e riconciliazione verificati. |

Il perimetro accettato copre **TD01 ordinaria B2B nazionale**, FPR12, EUR,
cedente RF01, esigibilità immediata e operazioni imponibili. Il codice imposta
questi valori nell'XML (RF01 è il default e può essere sovrascritto nel
percorso di dominio). Sono fuori perimetro PA, B2C, estero, TD04 e altri tipi
documento, aliquota zero e Natura, reverse charge, split payment, regimi
speciali, bollo, ritenute, casse previdenziali, sconti di testata e allegati.
L'aliquota corretta per ciascuna operazione è fornita dalla sorgente e
verificata secondo la lista autorizzata dal referente fiscale.

## 2. Contratto minimo approvato per JSON

| Area | Obblighi e limiti del pilot |
| --- | --- |
| Testata | `invoice_id` intero 1–2.147.483.647, stabile e univoco nella sorgente autorizzata. `numero_fattura` da 1 a 20 caratteri con almeno una cifra. `data` ISO `YYYY-MM-DD` esplicita, anche in caso di retry. Il REST attuale usa la data corrente se manca. |
| Soggetti | `cedente` e `destinatario` con denominazione 1–80, P.IVA italiana di 11 cifre con controllo formale, indirizzo 1–60, CAP di 5 cifre, comune 1–60, provincia italiana di 2 lettere. Paese fiscale e nazione IT. Codice destinatario di 7 caratteri maiuscoli alfanumerici o `0000000` secondo il canale confermato dall'operatore. |
| Righe | Da 1 a 1.000 righe e corpo HTTP massimo 1 MiB, soglie operative approvate. Descrizione da 1 a 1.000 caratteri. Quantità positiva, fino a 12 interi e 8 decimali. Prezzo unitario da zero, fino a 11 interi e 8 decimali. Aliquote ammesse 4, 5, 10, 22 con massimo due decimali. Sconto percentuale di riga tra 0 e 100, massimo due decimali, default zero; le righe a zero e lo sconto integrale seguono i casi rifiutati/accettati fissati nei test fiscali. |
| Importi | Prezzo totale di riga, imponibile e imposta per riepilogo, totale documento entro 99.999.999.999,99 EUR ciascuno, limite di rappresentazione XSD. Respingerli prima della generazione se eccedono il limite. Accettare decimali come stringhe con punto, senza esponenti, per preservare la precisione nel passaggio JSON. |
| Rifiuti | Campi vuoti, inattesi o incompatibili con il perimetro, valori fuori scala, nessuna riga e duplicato con contenuto diverso devono produrre un errore esplicito, senza XML consegnabile. La stessa richiesta ripetuta deve ricondurre allo stesso esito. |

I limiti operativi della tabella sono approvati, ma restano da implementare e
verificare in M1/M2. Attualmente Pydantic richiede almeno una riga e accetta
aliquote da 0 a 100. Il tracciato locale limita `NumeroLinea` a 9.999 e gli
importi a due decimali a 11 cifre intere. La conformità tecnica di un XML
dipende anche dai vincoli del tracciato sul contenuto dei campi.

## 3. Regole monetarie e casi eseguiti

Il codice usa `Decimal`, applica lo sconto alla riga con piena precisione, arrotonda quantità × prezzo × (1 − sconto/100) al centesimo con `ROUND_HALF_UP` e somma i totali riga per aliquota. Per ciascun riepilogo calcola IVA = imponibile × aliquota / 100, arrotondata al centesimo con la stessa regola. Il totale documento somma gli imponibili e le imposte dei riepiloghi. Il generatore riusa gli importi calcolati e serializza quantità e prezzi unitari con 2–8 decimali.

| Caso | Input per riga (quantità × prezzo, IVA, sconto) | Prezzi totali di riga | Imponibile / IVA / totale EUR | XSD locale |
| --- | --- | --- | --- | --- |
| Base | 2 × 50, 22%, 0% | 100,00 | 100,00 / 22,00 / 122,00 | Valido |
| Sconto e due aliquote | 2 × 50, 22%, 10% + 1 × 20, 10%, 0% | 90,00 + 20,00 | 110,00 / 21,80 / 131,80 | Valido |
| Mezzo centesimo di riga | 3 righe da 1 × 0,335, 22%, 0% | 0,34 × 3 | 1,02 / 0,22 / 1,24 | Valido |
| Mezzo centesimo di IVA | 1 × 0,05, 10%, 0% | 0,05 | 0,05 / 0,01 / 0,06 | Valido |
| Aliquota zero | 1 × 10, 0%, 0% | 10,00 | 10,00 / 0,00 / 10,00 | Valido anche senza Natura. Il pilot deve respingere questo input. |
| Superamento del limite importi | 2 × 50.000.000.000, 22%, 0% | 100.000.000.000,00 | 100.000.000.000,00 / 22.000.000.000,00 / 122.000.000.000,00 | Respinto. Il pilot deve intercettarlo prima della generazione. |

Per il secondo caso, verificati i riepiloghi **10% → 20,00 di imponibile e 2,00 di imposta** e **22% → 90,00 e 19,80**. I sei casi hanno invocato `calculate_totals` e `build_fatturapa_tree` sul commit indicato, con scritture di stato sostituite da uno stub e controllo tramite l'XSD incluso. I risultati riguardano il motore e lo schema locale.

La suite del repository ha riportato **24 test superati e 1 saltato**. Il test saltato richiede un PostgreSQL di test configurato e riguarda la visibilità dello stato tra sessioni. Non è stato eseguito un collaudo con l’applicativo sorgente reale o con SdI.

La politica monetaria e i casi riportati sono accettati come contratto M0.
Prima del pilot il referente fiscale deve comunque registrare la propria
verifica formale del tracciato ufficiale applicabile e dei controlli SdI
00421 (imposta), 00422 (imponibile), 00423 (totale riga) e della coerenza
aliquota zero/Natura. Le tolleranze dei controlli SdI descrivono criteri di
scarto; la validazione XSD locale non certifica la conformità fiscale.

## 4. Responsabilità e minima gestione dei dati

| Ruolo da nominare | Responsabilità ed evidenza |
| --- | --- |
| Responsabile di prodotto | Firma perimetro, non-obiettivi, consegna all'operatore e assenza di invio integrato. |
| Owner del sistema sorgente e, se diverso, owner dello schema | Confermano applicativo, mapping, responsabilità sulla qualità, regole di immutabilità dei documenti consegnati, account di servizio e gestione delle modifiche allo schema. |
| Referente fiscale competente | Firma tipi documento, aliquote applicabili, regole ed esempi. Approva il processo esterno di emissione con chi lo gestisce. |
| Operatore/reviewer fatturazione delegato | Accede alle fatture di competenza tramite le route di review Fluxura, esamina l'XML e registra nel prodotto decisione, identità, data e hash della versione. L'eventuale emissione segue il processo esterno. |
| Titolare del trattamento e referente IT/operations | Il titolare approva finalità, base giuridica, ruoli e tempi. IT applica isolamento, accessi, logging, cancellazione e procedure di ripristino. Chi presidia la conservazione attesta il processo esterno applicabile. |

**Accesso.** Sono accettati API autenticata, autorizzazioni per
soggetto/fattura, download riservato a operatori delegati, TLS e cifratura di
storage e backup. Nessun XML in URL pubblici, log, Flower o messaggi
diagnostici. Limitare accessi a broker, risultati Celery, database e storage;
registrare decisione, reviewer, data e hash della versione XML. Le route di
revisione usano token Bearer distinti mappati a identità configurate come
secret. Gli endpoint di ingestione non hanno ancora autenticazione generale
e l'XML resta su disco locale del worker: usare dati sintetici fino al
completamento dei controlli di accesso e deploy.

**Conservazione operativa e cancellazione.** Sono accettate come soglie iniziali payload e risultati di coda fino a 7 giorni, XML di lavorazione o consegna fino a 30 giorni dopo chiusura operativa e log di audit minimizzati fino a 90 giorni. Il titolare deve confermarne l'applicabilità prima del pilot. Definire un limite anche per pratiche senza esito. Misurare i tempi dei backup e applicare le scadenze dopo ogni ripristino. Inventariare copie, esportazioni, staging, errori, backup e risultati delle code. Cancellazione automatizzata con prova dell'esito ed eccezioni tracciate per obblighi di legge e contenzioso. Prima di eliminare una copia operativa necessaria, verificare la presa in carico dal processo esterno.

**Conservazione a norma.** Il processo esterno deve assegnare la responsabilità delle fatture emesse/ricevute, verificare il versamento e la reperibilità degli originali e recepire le durate civilistiche e fiscali applicabili. Il termine ordinario civilistico dell'art. 2220 è decennale. Il referente verifica decorrenza, estensioni ed eccezioni. La retention operativa di Fluxura riguarda copie di lavorazione.

## 5. Registro di chiusura M0

| Criterio di uscita | Stato | Evidenza necessaria |
| --- | --- | --- |
| Perimetro e non-obiettivi approvati | Decisioni accettate il 20 dicembre 2026 | Conferma del richiedente: tutte le proposte M0 accettate; JSON/TD01 per il pilot, review interna REST e `1.0.0` senza invio. |
| Regole documentate con esempi verificabili | Contratto e casi M0 accettati; implementazione parziale | Verifica formale del referente fiscale e completamento dei test M1 prima del pilot. |
| Responsabilità definite | Ruoli e controlli accettati come requisiti; assegnazioni non registrate | Nomi dei responsabili, sistema sorgente effettivo, assegnazione accessi e approvazione operativa della retention prima del pilot. |

Le decisioni di design M0 sono chiuse per procedere con l'implementazione.
I riscontri operativi e professionali indicati nella colonna finale restano
gate prima del pilot con dati reali. Registrare per ciascuno
**decisore · data · esito · riferimento all'evidenza**.

### Riferimenti

- [Roadmap Fluxura al commit verificato](piano_implementazione_release.md)
- [Specifiche tecniche SdI, copia dell'Allegato A v1.9.1](https://www.fiscoetasse.com/files/21704/e-fatture-specifiche-tecniche191-2026.pdf), da riscontrare con il pacchetto ufficiale usato al rilascio.
- [DPR 633/1972, art. 21](https://www.normattiva.it/atto/caricaDettaglioAtto?atto.articolo.numero=21&atto.articolo.sottoArticolo=1&atto.tipoDettaglio=vigente&atto.codiceRedazionale=072U0633&atto.dataPubblicazioneGazzetta=1972-11-11)
- [Agenzia delle Entrate, conservazione delle fatture elettroniche e art. 39 DPR 633/1972](https://agenziaentrate.gov.it/portale/web/guest/aree-tematiche/fatturazione-elettronica/guida-fatturazione-elettronica/come-predisporre-inviare-ricevere-fe/come-si-conservano-fe)
- [Codice civile, art. 2220](https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:regio.decreto:1942-03-16;262~art2220)
- [GDPR, artt. 5, 6, 17 e 32](https://eur-lex.europa.eu/eli/reg/2016/679/oj/?locale=it)
