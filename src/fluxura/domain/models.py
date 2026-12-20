"""Modelli di dominio della pipeline fatture.

Qui sono definiti i tipi principali scambiati tra i vari servizi: stato
fattura, riga fattura e payload complessivo.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from fluxura.domain.money import as_decimal


class InvoiceStatus(StrEnum):
    """Stati logici del ciclo di vita di una fattura nella pipeline."""

    ESTRATTA = "estratta"
    CALCOLATA = "calcolata"
    XML_GENERATO = "xml_generato"
    VERIFICATA = "verificata"
    ERRORE_VALIDAZIONE = "errore_validazione"
    INVIATA = "inviata"
    ERRORE = "errore"


class OutputReviewStatus(StrEnum):
    """Esito di revisione umana associato a una specifica versione XML."""

    IN_ATTESA = "in_attesa"
    APPROVATA = "approvata"
    RIFIUTATA = "rifiutata"


@dataclass(slots=True)
class InvoiceLine:
    """Rappresenta una singola riga economica della fattura."""

    descrizione: str
    quantita: Decimal
    prezzo_unitario: Decimal
    aliquota_iva: Decimal
    sconto_percentuale: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        # Decimal(str(...)) evita di incorporare nel dominio gli errori binari dei float JSON/Python.
        self.quantita = as_decimal(self.quantita)
        self.prezzo_unitario = as_decimal(self.prezzo_unitario)
        self.aliquota_iva = as_decimal(self.aliquota_iva)
        self.sconto_percentuale = as_decimal(self.sconto_percentuale)

    def to_dict(self) -> dict:
        """Serializza la riga in un dizionario JSON-friendly."""
        return {
            "descrizione": self.descrizione,
            # Le stringhe preservano esattamente i decimali attraversando Celery/JSON.
            "quantita": str(self.quantita),
            "prezzo_unitario": str(self.prezzo_unitario),
            "aliquota_iva": str(self.aliquota_iva),
            "sconto_percentuale": str(self.sconto_percentuale),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "InvoiceLine":
        """Ricostruisce ``InvoiceLine`` da un dizionario serializzato."""
        return cls(**data)


@dataclass(slots=True)
class InvoicePayload:
    """Payload completo della fattura lungo le fasi di orchestrazione."""

    invoice_id: int
    cedente: dict
    destinatario: dict
    numero_fattura: str
    data: date
    linee: list[InvoiceLine]

    def to_dict(self) -> dict:
        """Converte il payload in formato serializzabile su code/task queue."""
        return {
            "invoice_id": self.invoice_id,
            "cedente": self.cedente,
            "destinatario": self.destinatario,
            "numero_fattura": self.numero_fattura,
            "data": self.data.isoformat(),
            "linee": [linea.to_dict() for linea in self.linee],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "InvoicePayload":
        """Deserializza il payload rigenerando anche le righe tipizzate."""
        return cls(
            invoice_id=data["invoice_id"],
            cedente=data["cedente"],
            destinatario=data["destinatario"],
            numero_fattura=data["numero_fattura"],
            data=date.fromisoformat(data["data"]),
            linee=[InvoiceLine.from_dict(linea) for linea in data["linee"]],
        )
