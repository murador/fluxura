from datetime import date
from decimal import Decimal

from fluxura.domain.models import InvoiceLine, InvoicePayload
from fluxura.domain.money import decimal_xml_text
from fluxura.ingestion.schemas import InvoiceIn


PARTY = {
    "denominazione": "Azienda Test",
    "piva": "01234567890",
    "indirizzo": "Via 1",
    "cap": "00100",
    "comune": "Roma",
    "provincia": "RM",
}


def test_decimal_values_round_trip_as_strings():
    payload = InvoicePayload(
        invoice_id=1,
        cedente=PARTY,
        destinatario=PARTY,
        numero_fattura="1/2026",
        data=date(2026, 1, 1),
        linee=[InvoiceLine("x", Decimal("1.125"), Decimal("0.335"), Decimal("22.00"))],
    )

    encoded = payload.to_dict()
    restored = InvoicePayload.from_dict(encoded)

    assert encoded["linee"][0]["quantita"] == "1.125"
    assert encoded["linee"][0]["prezzo_unitario"] == "0.335"
    assert restored.linee[0].quantita == Decimal("1.125")
    assert restored.linee[0].prezzo_unitario == Decimal("0.335")


def test_ingestion_schema_preserves_decimal_precision():
    message = {
        "invoice_id": 2,
        "numero_fattura": "2/2026",
        "cedente": PARTY,
        "destinatario": PARTY,
        "linee": [
            {
                "descrizione": "x",
                "quantita": "1.125",
                "prezzo_unitario": "0.335",
                "aliquota_iva": "22.00",
            }
        ],
    }

    line = InvoiceIn.model_validate(message).to_payload().linee[0]
    assert line.quantita == Decimal("1.125")
    assert line.prezzo_unitario == Decimal("0.335")


def test_xml_decimal_format_ignores_database_trailing_zeros():
    assert decimal_xml_text(Decimal("1.1250000000")) == "1.125"
