"""Utility condivise per rappresentare e formattare valori decimali."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CENT = Decimal("0.01")
HUNDRED = Decimal("100")
ROUNDING = ROUND_HALF_UP


def as_decimal(value: Decimal | int | float | str) -> Decimal:
    """Converte i numeri usando la loro rappresentazione testuale decimale."""
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Valore decimale non valido: {value!r}") from exc
    if not result.is_finite():
        raise ValueError("I valori decimali devono essere finiti")
    return result


def quantize_money(value: Decimal) -> Decimal:
    """Applica la regola contabile condivisa: centesimi con ROUND_HALF_UP."""
    return value.quantize(CENT, rounding=ROUNDING)


def money_text(value: Decimal) -> str:
    """Formatta un importo monetario a due decimali per il payload/XML."""
    return format(quantize_money(value), ".2f")


def decimal_xml_text(value: Decimal, *, min_scale: int = 2, max_scale: int = 8) -> str:
    """Formatta quantità/prezzi entro le scale decimali ammesse dal tracciato."""
    # La normalizzazione ignora gli zeri aggiunti dal tipo Numeric del driver,
    # senza ridurre la precisione effettiva del valore.
    result = as_decimal(value).normalize()
    text = format(result, "f")
    scale = len(text.partition(".")[2])
    if scale > max_scale:
        raise ValueError(f"Il valore {text} supera {max_scale} decimali")
    if scale < min_scale:
        text = f"{text}.{''.ljust(min_scale, '0')}" if "." not in text else text + "0" * (min_scale - scale)
    return text
