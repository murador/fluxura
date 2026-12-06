# Fluxura M0 — Perimetro e criteri fiscali

6 dicembre 2026 · P0 · Prerequisito per `0.2.0` · **Proposta da approvare**

Verifica tecnica su Fluxura `0.1.0`, commit [487b815](https://github.com/murador/fluxura/tree/487b815ad150bb38aab2ab31d74babe20e8e1f65). La chiusura richiede evidenza delle decisioni del responsabile di prodotto, del referente fiscale e dei titolari delle responsabilità sui dati.

## 1. Sorgente e perimetro di rilascio

| Tema | Evidenza | Decisione proposta |
| --- | --- | --- |
| Ingresso JSON | `POST /invoices` valida via Pydantic e accoda. Il payload, incluse anagrafiche e righe, passa in Celery. | JSON come unico ingresso del pilot, alimentato da un esportatore autorizzato dell'applicativo di fatturazione. Registrare nome del sistema, referente e versione del contratto. |
| Lettura PostgreSQL | `POST /invoices/{invoice_id}/process` legge `invoices` e `invoice_lines`. API e worker leggono in momenti distinti. L'adattatore costruisce il payload senza applicare lo stesso schema Pydantic. Lo schema demo e il seed sono documentati. Alembic gestisce solo `invoice_processing_state`. | PostgreSQL per lo stato Fluxura. Abilitare l'ingresso PostgreSQL solo dopo identificazione di sistema, schema e owner reali, approvazione del mapping, credenziale sorgente in sola lettura, lettura coerente testata e validazione condivisa. |
| Output | Generatore con file locale `fattura_<id>.xml`. La verifica registra `VERIFICATA` dopo il controllo XSD. | Consegnare tramite area protetta l'XML XSD-valido e il suo esito tecnico. L'operatore effettua il controllo funzionale fuori da Fluxura. Se il controllo deve avvenire nel prodotto, inserire un gate con esiti, identità, data e riferimento alla versione del documento prima del pilot. |
| Trasmissione | La catena invoca ancora `send_pec`. Lo stub controlla l'esistenza del file e lo stato `INVIATA` resta riservato. L'hook di approvazione restituisce sempre `True`. | **`1.0.0` senza invio PEC/SDI da Fluxura.** Terminare la catena all'output verificato. L'eventuale emissione avviene mediante il processo esterno autorizzato. Se l'invio integrato è inderogabile, bloccare `1.0.0` fino a una milestone provider con invio, ricevute, scarti, retry idempotenti e riconciliazione verificati. |

La proposta copre **TD01 ordinaria B2B nazionale**, FPR12, EUR, cedente RF01, esigibilità immediata e operazioni imponibili. Il codice imposta questi valori nell'XML (RF01 è il default e può essere sovrascritto nel percorso di dominio). Sono fuori perimetro PA, B2C, estero, TD04 e altri tipi documento, aliquota zero e Natura, reverse charge, split payment, regimi speciali, bollo, ritenute, casse previdenziali, sconti di testata e allegati. L'aliquota corretta per ciascuna operazione è fornita dalla sorgente e verificata secondo la lista autorizzata dal referente fiscale.

## 2. Contratto minimo proposto per JSON

| Area | Obblighi e limiti del pilot |
| --- | --- |
| Testata | `invoice_id` intero 1–2.147.483.647, stabile e univoco nella sorgente autorizzata. `numero_fattura` da 1 a 20 caratteri con almeno una cifra. `data` ISO `YYYY-MM-DD` esplicita, anche in caso di retry. Il REST attuale usa la data corrente se manca. |
| Soggetti | `cedente` e `destinatario` con denominazione 1–80, P.IVA italiana di 11 cifre con controllo formale, indirizzo 1–60, CAP di 5 cifre, comune 1–60, provincia italiana di 2 lettere. Paese fiscale e nazione IT. Codice destinatario di 7 caratteri maiuscoli alfanumerici o `0000000` secondo il canale confermato dall'operatore. |
| Righe | Da 1 a 1.000 righe e corpo HTTP massimo 1 MiB, soglie operative proposte. Descrizione da 1 a 1.000 caratteri. Quantità positiva, fino a 12 interi e 8 decimali. Prezzo unitario da zero, fino a 11 interi e 8 decimali. Aliquote proposte 4, 5, 10, 22 con massimo due decimali, soggette ad approvazione fiscale. Sconto percentuale di riga tra 0 e 100, massimo due decimali, default zero. Confermare la gestione delle righe a zero e dello sconto integrale. |
| Importi | Prezzo totale di riga, imponibile e imposta per riepilogo, totale documento entro 99.999.999.999,99 EUR ciascuno, limite di rappresentazione XSD. Respingerli prima della generazione se eccedono il limite. Accettare decimali come stringhe con punto, senza esponenti, per preservare la precisione nel passaggio JSON. |
| Rifiuti | Campi vuoti, inattesi o incompatibili con il perimetro, valori fuori scala, nessuna riga e duplicato con contenuto diverso devono produrre un errore esplicito, senza XML consegnabile. La stessa richiesta ripetuta deve ricondurre allo stesso esito. |

I limiti operativi della tabella sono proposte da implementare o verificare in M1/M2. Attualmente Pydantic richiede almeno una riga e accetta aliquote da 0 a 100. Il tracciato locale limita `NumeroLinea` a 9.999 e gli importi a due decimali a 11 cifre intere. La conformità tecnica di un XML dipende anche dai vincoli del tracciato sul contenuto dei campi.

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

Il referente fiscale deve approvare per iscritto l'ordine degli arrotondamenti e gli importi attesi, inclusi sconto integrale, prezzo zero e aliquote multiple. Prima del pilot verificare il tracciato ufficiale applicabile e i controlli SdI 00421 (imposta), 00422 (imponibile), 00423 (totale riga) e la coerenza aliquota zero/Natura. Le tolleranze dei controlli SdI descrivono criteri di scarto. I valori attesi nei test Fluxura devono coincidere esattamente con la politica approvata. Il caso ad aliquota zero dimostra che la validazione XSD può accettare un documento fuori perimetro fiscale.

## 4. Responsabilità e minima gestione dei dati

| Ruolo da nominare | Responsabilità ed evidenza |
| --- | --- |
| Responsabile di prodotto | Firma perimetro, non-obiettivi, consegna all'operatore e assenza di invio integrato. |
| Owner del sistema sorgente e, se diverso, owner dello schema | Confermano applicativo, mapping, responsabilità sulla qualità, regole di immutabilità dei documenti consegnati, account di servizio e gestione delle modifiche allo schema. |
| Referente fiscale competente | Firma tipi documento, aliquote applicabili, regole ed esempi. Approva il processo esterno di emissione con chi lo gestisce. |
| Operatore fatturazione delegato | Accede alle fatture di competenza, controlla il documento e registra ID/versione, esito, identità e data nel registro operativo protetto. L'eventuale emissione segue il processo esterno. |
| Titolare del trattamento e referente IT/operations | Il titolare approva finalità, base giuridica, ruoli e tempi. IT applica isolamento, accessi, logging, cancellazione e procedure di ripristino. Chi presidia la conservazione attesta il processo esterno applicabile. |

**Accesso.** API autenticata, autorizzazioni per soggetto/fattura, download riservato a operatori delegati, TLS, cifratura di storage e backup. Nessun XML in URL pubblici, log, Flower o messaggi diagnostici. Limitare accessi a broker, risultati Celery, database e storage. Audit protetto di accessi, download e cancellazioni con soli metadati indispensabili. Oggi l'API è senza autenticazione e l'XML è su disco del worker. Usare dati sintetici fino alla verifica di questi controlli.

**Conservazione operativa e cancellazione.** Come soglie iniziali da far approvare al titolare, proposti payload e risultati di coda fino a 7 giorni, XML di lavorazione o consegna fino a 30 giorni dopo chiusura operativa e log di audit minimizzati fino a 90 giorni. Definire un limite anche per pratiche senza esito. Misurare i tempi dei backup e applicare le scadenze dopo ogni ripristino. Inventariare copie, esportazioni, staging, errori, backup e risultati delle code. Cancellazione automatizzata con prova dell'esito ed eccezioni tracciate per obblighi di legge e contenzioso. Prima di eliminare una copia operativa necessaria, verificare la presa in carico dal processo esterno.

**Conservazione a norma.** Il processo esterno deve assegnare la responsabilità delle fatture emesse/ricevute, verificare il versamento e la reperibilità degli originali e recepire le durate civilistiche e fiscali applicabili. Il termine ordinario civilistico dell'art. 2220 è decennale. Il referente verifica decorrenza, estensioni ed eccezioni. La retention operativa di Fluxura riguarda copie di lavorazione.

## 5. Registro di chiusura M0

| Criterio di uscita | Stato | Evidenza necessaria |
| --- | --- | --- |
| Perimetro e non-obiettivi approvati | Proposta pronta | Decisione del responsabile di prodotto su JSON, TD01, consegna all'operatore e `1.0.0` senza invio. |
| Regole documentate con esempi verificabili | Calcoli e XSD eseguiti. Approvazione aperta. | Esito firmato dal referente fiscale sul set di casi e sui casi limite, con eventuali correzioni per M1. |
| Responsabilità definite | Ruoli proposti. Nomine aperte. | Nomi e accettazione delle responsabilità, sistema sorgente effettivo, assegnazione degli accessi e approvazione dei tempi di retention. |

Per ciascuna decisione registrare **decisore · data · esito · riferimento all'evidenza**. M0 resta aperta fino a questi riscontri. La milestone definisce il contratto. L'implementazione e i test dei controlli passano a M1/M2/M3.

### Riferimenti

- [Roadmap Fluxura al commit verificato](https://github.com/murador/fluxura/blob/487b815ad150bb38aab2ab31d74babe20e8e1f65/docs/piano_implementazione_release.md)
- [Specifiche tecniche SdI, copia dell'Allegato A v1.9.1](https://www.fiscoetasse.com/files/21704/e-fatture-specifiche-tecniche191-2026.pdf), da riscontrare con il pacchetto ufficiale usato al rilascio.
- [DPR 633/1972, art. 21](https://www.normattiva.it/atto/caricaDettaglioAtto?atto.articolo.numero=21&atto.articolo.sottoArticolo=1&atto.tipoDettaglio=vigente&atto.codiceRedazionale=072U0633&atto.dataPubblicazioneGazzetta=1972-11-11)
- [Agenzia delle Entrate, conservazione delle fatture elettroniche e art. 39 DPR 633/1972](https://agenziaentrate.gov.it/portale/web/guest/aree-tematiche/fatturazione-elettronica/guida-fatturazione-elettronica/come-predisporre-inviare-ricevere-fe/come-si-conservano-fe)
- [Codice civile, art. 2220](https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:regio.decreto:1942-03-16;262~art2220)
- [GDPR, artt. 5, 6, 17 e 32](https://eur-lex.europa.eu/eli/reg/2016/679/oj/?locale=it)
