"""Calcolo fiscale condiviso tra la pipeline e il generatore XML."""

from collections import defaultdict
from decimal import Decimal, localcontext

from fluxura.domain.models import InvoicePayload, InvoiceStatus
from fluxura.domain.money import (
    HUNDRED,
    as_decimal,
    decimal_xml_text,
    money_text,
    quantize_money,
)
from fluxura.infrastructure.repository import InvoiceRepository

repo = InvoiceRepository()


def calculate_totals(payload: InvoicePayload) -> dict:
    """Calcola righe e riepiloghi IVA usando Decimal e la regola di arrotondamento comune."""
    line_results: list[dict[str, str]] = []
    taxable_by_rate: dict[Decimal, Decimal] = defaultdict(Decimal)

    # La precisione esplicita copre la moltiplicazione dei massimi ammessi da XSD (prezzo x quantità).
    with localcontext() as context:
        context.prec = 60
        for index, line in enumerate(payload.linee, start=1):
            quantity = as_decimal(line.quantita)
            unit_price = as_decimal(line.prezzo_unitario)
            rate = _percentage(line.aliquota_iva, "aliquota IVA")
            discount = _percentage(line.sconto_percentuale, "sconto")
            if quantity <= 0 or unit_price < 0:
                raise ValueError("La quantità deve essere positiva e il prezzo non negativo")
            # Validare qui i limiti di precisione XSD evita di persistere CALCOLATA
            # per valori che non potrebbero essere rappresentati nel documento fiscale.
            decimal_xml_text(quantity)
            decimal_xml_text(unit_price)

            discounted_total = unit_price * quantity * (HUNDRED - discount) / HUNDRED
            line_total = quantize_money(discounted_total)
            taxable_by_rate[rate] += line_total
            line_results.append(
                {
                    "numero_linea": str(index),
                    "quantita": str(quantity),
                    "prezzo_unitario": str(unit_price),
                    "sconto_percentuale": money_text(discount),
                    "aliquota_iva": money_text(rate),
                    "prezzo_totale": money_text(line_total),
                }
            )

        vat_summary = []
        for rate, taxable in sorted(taxable_by_rate.items()):
            tax = quantize_money(taxable * rate / HUNDRED)
            vat_summary.append(
                {
                    "aliquota_iva": money_text(rate),
                    "imponibile": money_text(taxable),
                    "iva": money_text(tax),
                }
            )

        taxable_total = sum(taxable_by_rate.values(), Decimal("0"))
        tax_total = sum((as_decimal(item["iva"]) for item in vat_summary), Decimal("0"))
        totals = {
            "imponibile": money_text(taxable_total),
            "iva": money_text(tax_total),
            "totale": money_text(taxable_total + tax_total),
        }

    result = {
        "payload": payload.to_dict(),
        "calcolo": {
            "linee": line_results,
            "riepilogo_iva": vat_summary,
            "totali": totals,
        },
        # Mantiene il campo già esposto dal servizio per i consumatori esistenti.
        "totali": totals,
    }
    repo.set_status(payload.invoice_id, InvoiceStatus.CALCOLATA)
    return result


def _percentage(value: Decimal, label: str) -> Decimal:
    decimal_value = as_decimal(value)
    # quantizza il valore per assicurarsi che abbia al massimo due decimali,
    # come richiesto dal tipo XML per percentuali.
    # quantize_money assicura due decimali.
    # quantize_money non calcola un importo: arrotonda un Decimal al centesimo più vicino,
    # restituendo un valore con due cifre decimali. Usa ROUND_HALF_UP, quindi, 
    # per esempio, 12,345 diventa 12,35 e 12,344 diventa 12,34. 
    # La regola è definita in money.py.
    normalized = quantize_money(decimal_value)
    if normalized != decimal_value or not Decimal("0") <= normalized <= HUNDRED:
        raise ValueError(f"{label} deve avere al massimo due decimali ed essere tra 0 e 100")
    return normalized
