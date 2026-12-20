"""Generazione XML FatturaPA dai valori economici calcolati e verificabili."""

import hashlib
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from lxml import etree

from fluxura.config import settings
from fluxura.domain.models import InvoicePayload, InvoiceStatus
from fluxura.domain.money import as_decimal, decimal_xml_text, money_text
from fluxura.infrastructure.repository import InvoiceRepository

repo = InvoiceRepository()

NS = "http://ivaservizi.agenziaentrate.gov.it/docs/xsd/fatture/v1.2"


# Crea un elemento XML figlio e, se presente, ne imposta il testo.
def _add(parent: etree._Element, tag: str, text: str | None = None) -> etree._Element:
    element = etree.SubElement(parent, tag)
    if text is not None:
        element.text = text
    return element


# Aggiunge al soggetto i dati di sede richiesti dalla FatturaPA.
def _sede(parent: etree._Element, soggetto: dict) -> None:
    sede = _add(parent, "Sede")
    _add(sede, "Indirizzo", soggetto["indirizzo"])
    _add(sede, "CAP", soggetto["cap"])
    _add(sede, "Comune", soggetto["comune"])
    if soggetto.get("provincia"):
        _add(sede, "Provincia", soggetto["provincia"])
    _add(sede, "Nazione", soggetto.get("nazione", "IT"))


# Compone i dati identificativi e fiscali di cedente o cessionario.
def _dati_anagrafici(parent: etree._Element, soggetto: dict, regime: str | None = None) -> None:
    dati = _add(parent, "DatiAnagrafici")
    fiscale = _add(dati, "IdFiscaleIVA")
    _add(fiscale, "IdPaese", soggetto.get("paese", "IT"))
    _add(fiscale, "IdCodice", soggetto["piva"])
    _add(_add(dati, "Anagrafica"), "Denominazione", soggetto["denominazione"])
    if regime:
        _add(dati, "RegimeFiscale", regime)


# Costruisce l'albero XML FatturaPA usando payload e risultati del calcolo fiscale.
def build_fatturapa_tree(payload: InvoicePayload, calculation: dict) -> etree._Element:
    """Costruisce l'XML senza ricalcolare importi già determinati dal servizio fiscale."""
    calculated_lines = calculation["linee"]
    vat_summary = calculation["riepilogo_iva"]
    totals = calculation["totali"]
    if len(calculated_lines) != len(payload.linee):
        raise ValueError("Il calcolo deve contenere una riga per ogni riga fattura")

    root = etree.Element(f"{{{NS}}}FatturaElettronica", nsmap={"p": NS}, versione="FPR12")
    # La testata identifica i dati di trasmissione e le parti coinvolte nella fattura.
    header = _add(root, "FatturaElettronicaHeader")
    trasmissione = _add(header, "DatiTrasmissione")
    mittente = _add(trasmissione, "IdTrasmittente")
    _add(mittente, "IdPaese", payload.cedente.get("paese", "IT"))
    _add(mittente, "IdCodice", payload.cedente["piva"])
    _add(trasmissione, "ProgressivoInvio", str(payload.invoice_id)[-10:])
    _add(trasmissione, "FormatoTrasmissione", "FPR12")
    _add(trasmissione, "CodiceDestinatario", payload.destinatario.get("codice_destinatario", "0000000"))

    cedente = _add(header, "CedentePrestatore")
    _dati_anagrafici(cedente, payload.cedente, payload.cedente.get("regime_fiscale", "RF01"))
    _sede(cedente, payload.cedente)
    cessionario = _add(header, "CessionarioCommittente")
    _dati_anagrafici(cessionario, payload.destinatario)
    _sede(cessionario, payload.destinatario)

    # Il corpo riporta i dati del documento, le righe calcolate e i riepiloghi IVA.
    body = _add(root, "FatturaElettronicaBody")
    generali = _add(body, "DatiGenerali")
    documento = _add(generali, "DatiGeneraliDocumento")
    _add(documento, "TipoDocumento", "TD01")
    _add(documento, "Divisa", "EUR")
    _add(documento, "Data", payload.data.isoformat())
    _add(documento, "Numero", payload.numero_fattura)
    _add(documento, "ImportoTotaleDocumento", money_text(as_decimal(totals["totale"])))

    beni = _add(body, "DatiBeniServizi")
    for line, calculated in zip(payload.linee, calculated_lines, strict=True):
        detail = _add(beni, "DettaglioLinee")
        _add(detail, "NumeroLinea", calculated["numero_linea"])
        _add(detail, "Descrizione", line.descrizione)
        # Quantità/prezzo conservano i decimali ammessi da FatturaPA; gli importi
        # rimangono invece a due centesimi, come richiesto dal tipo XML del totale riga.
        _add(detail, "Quantita", decimal_xml_text(as_decimal(calculated["quantita"])))
        _add(detail, "PrezzoUnitario", decimal_xml_text(as_decimal(calculated["prezzo_unitario"])))
        discount = as_decimal(calculated["sconto_percentuale"])
        if discount:
            sconto = _add(detail, "ScontoMaggiorazione")
            _add(sconto, "Tipo", "SC")
            _add(sconto, "Percentuale", money_text(discount))
        _add(detail, "PrezzoTotale", money_text(as_decimal(calculated["prezzo_totale"])))
        _add(detail, "AliquotaIVA", money_text(as_decimal(calculated["aliquota_iva"])))

    # Il riepilogo è prodotto dal calcolo condiviso, senza ricalcolare imponibile o IVA.
    for summary in vat_summary:
        recap = _add(beni, "DatiRiepilogo")
        _add(recap, "AliquotaIVA", money_text(as_decimal(summary["aliquota_iva"])))
        _add(recap, "ImponibileImporto", money_text(as_decimal(summary["imponibile"])))
        _add(recap, "Imposta", money_text(as_decimal(summary["iva"])))
        _add(recap, "EsigibilitaIVA", "I")

    return root


# Serializza l'albero FatturaPA su disco e aggiorna lo stato della fattura.
def generate_fatturapa_xml(data: dict) -> Path:
    """Scrive su disco l'XML usando esclusivamente il risultato condiviso del calcolo."""
    payload = InvoicePayload.from_dict(data["payload"])
    calculation = data.get("calcolo")
    if calculation is None:
        raise ValueError("Il risultato del calcolo fiscale è obbligatorio per generare l'XML")
    root = build_fatturapa_tree(payload, calculation)

    output_dir = Path(settings.invoice_output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    xml_bytes = etree.tostring(
        root, encoding="UTF-8", xml_declaration=True, pretty_print=True
    )
    output_sha256 = hashlib.sha256(xml_bytes).hexdigest()
    file_path = output_dir / f"fattura_{payload.invoice_id}_{output_sha256}.xml"
    temporary_path = output_dir / f".{file_path.name}.{uuid4().hex}.tmp"
    try:
        temporary_path.write_bytes(xml_bytes)
        temporary_path.replace(file_path)
    finally:
        temporary_path.unlink(missing_ok=True)
    repo.set_status(payload.invoice_id, InvoiceStatus.XML_GENERATO, xml_path=str(file_path))
    return file_path
