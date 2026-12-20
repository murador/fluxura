"""Servizi di validazione tecnica XML FatturaPA."""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from lxml import etree

from fluxura.config import settings
from fluxura.domain.models import InvoiceStatus
from fluxura.infrastructure.repository import InvoiceRepository

repo = InvoiceRepository()
'''
Servizio per la validazione tecnica dei file XML delle fatture elettroniche
contro lo schema XSD ufficiale e gestione dello stato di approvazione.  
'''
DEFAULT_XSD_PATH = (
    Path(__file__).resolve().parents[1]
    / "schemas"
    / "fatturapa"
    / "Schema_del_file_xml_FatturaPA_v1.2.2.xsd"
)

'''
Percorso predefinito dello schema XSD per la validazione delle fatture elettroniche.
'''
@dataclass(frozen=True, slots=True)
class XsdError:
    """Singolo errore di validazione con posizione nel documento."""

    line: int
    column: int
    message: str
    path: str

    def __str__(self) -> str:
        return f"riga {self.line}, colonna {self.column}: {self.message} ({self.path})"

'''
Eccezione sollevata quando un file XML non è conforme allo schema XSD.
Contiene la lista degli errori di validazione riscontrati.  
'''
class XmlValidationError(ValueError):
    """XML non conforme allo schema XSD (o non well-formed)."""

    def __init__(self, errors: list[XsdError]):
        self.errors = errors
        super().__init__("; ".join(str(e) for e in errors))

'''
Risoluzione del percorso dello schema XSD da utilizzare.
'''
def resolve_xsd_path(xsd_path: Path | None = None) -> Path:
    """Sceglie l'XSD: argomento esplicito, poi settings, poi schema incluso."""
    if xsd_path is not None:
        return xsd_path
    if settings.xsd_path:
        return Path(settings.xsd_path)
    return DEFAULT_XSD_PATH

'''
Caricamento e caching dello schema XSD.
Viene utilizzato il caching per evitare ricaricamenti ripetuti dello schema.
Attenzione: il caching è limitato a 4 schemi diversi con un meccanismo LRU (Least Recently Used).
'''
@lru_cache(maxsize=4)
def _load_schema(xsd_path: str) -> etree.XMLSchema:
    """Carica e cachea lo schema; nessun accesso di rete durante il parsing."""
    parser = etree.XMLParser(no_network=True, resolve_entities=False)
    return etree.XMLSchema(etree.parse(xsd_path, parser))

'''
Validazione di un file XML contro lo schema XSD.
Imposta lo stato della fattura e solleva eccezioni in caso di errori.
'''
def validate_xml(xml_path: Path, xsd_path: Path | None = None) -> bool:
    """Valida l'XML contro l'XSD; la revisione umana determina lo stato VERIFICATA.

    In caso di errore imposta ERRORE_VALIDAZIONE e solleva ``XmlValidationError``.
    """
    invoice_id = invoice_id_from_xml_path(xml_path)
    schema = _load_schema(str(resolve_xsd_path(xsd_path)))
    parser = etree.XMLParser(no_network=True, resolve_entities=False)

    try:
        xml_doc = etree.parse(str(xml_path), parser)
    except etree.XMLSyntaxError as exc:
        errors = [
            XsdError(e.line, e.column, e.message, "")
            for e in exc.error_log
        ] or [XsdError(0, 0, str(exc), "")]
        _fail(invoice_id, errors)

    # FatturaPA non usa DTD: rifiutarle chiude la porta a XXE ed entity expansion.
    if xml_doc.docinfo.internalDTD is not None or xml_doc.docinfo.externalDTD is not None:
        _fail(invoice_id, [XsdError(0, 0, "DTD/entità non ammesse nel documento", "")])

    if not schema.validate(xml_doc):
        _fail(
            invoice_id,
            [XsdError(e.line, e.column, e.message, e.path or "") for e in schema.error_log],
        )

    return True


def _fail(invoice_id: int, errors: list[XsdError]) -> None:
    error = XmlValidationError(errors)
    try:
        repo.set_status(invoice_id, InvoiceStatus.ERRORE_VALIDAZIONE, error=str(error))
    except Exception as persistence_error:
        # Mantiene sia la diagnosi XSD sia il guasto DB quando non è possibile
        # registrare la validazione fallita nello stato persistente.
        raise ExceptionGroup(
            f"Validazione XML fallita e errore non persistito per fattura {invoice_id}",
            [error, persistence_error],
        )
    raise error


def invoice_id_from_xml_path(xml_path: Path) -> int:
    """Estrae l'identificativo dal nome fattura, con hash opzionale per i legacy."""
    parts = xml_path.stem.split("_")
    if len(parts) not in {2, 3} or parts[0] != "fattura" or not parts[1].isdecimal():
        raise ValueError(f"Nome file XML non valido: {xml_path.name}")
    if len(parts) == 3 and (
        len(parts[2]) != 64 or any(char not in "0123456789abcdef" for char in parts[2])
    ):
        raise ValueError(f"Versione XML non valida nel nome file: {xml_path.name}")
    return int(parts[1])