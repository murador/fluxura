"""Servizio di invio via PEC (stub)."""

from pathlib import Path

def send_via_pec(xml_path: Path) -> None:
    """Stub per l'integrazione PEC/SDI; non dichiara un invio che non è avvenuto."""
    # Lo stato INVIATA è riservato alla futura conferma del provider, non al passaggio
    # attraverso questo placeholder che non esegue alcuna trasmissione di rete.
    if not xml_path.is_file():
        raise FileNotFoundError(f"XML fattura non trovato: {xml_path}")
