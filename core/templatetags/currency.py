import decimal
from django import template

register = template.Library()


@register.filter(name="vnd")
def vnd(value, symbol="đ"):
    """
    Format a number as Vietnamese Dong with thousands separator dot (.).
    Examples:
        30000 -> "30.000 đ"
        -30000 -> "-30.000 đ"
        0 -> "0 đ"
        None -> "0 đ"
        "50000" -> "50.000 đ"
        30000, "VNĐ" -> "30.000 VNĐ"
        30000, "" -> "30.000"
    """
    if value is None or value == "":
        formatted = "0"
    else:
        try:
            if isinstance(value, str):
                cleaned = value.strip().replace(",", "").replace(".", "")
                # Handle possible negative string like "-30000"
                num = decimal.Decimal(cleaned)
            else:
                num = decimal.Decimal(str(value))

            int_val = int(round(num))
            abs_val = abs(int_val)
            formatted = f"{abs_val:,}".replace(",", ".")
            if int_val < 0:
                formatted = f"-{formatted}"
        except (ValueError, TypeError, decimal.InvalidOperation):
            formatted = str(value)

    if symbol:
        return f"{formatted} {symbol}".strip()
    return formatted


@register.filter(name="vnd_signed")
def vnd_signed(value, symbol="đ"):
    """
    Format with leading + for positive, - for negative:
        50000 -> "+50.000 đ"
        -30000 -> "-30.000 đ"
        0 -> "0 đ"
    """
    if value is None or value == "":
        formatted = "0"
        sign = ""
    else:
        try:
            if isinstance(value, str):
                cleaned = value.strip().replace(",", "").replace(".", "")
                num = decimal.Decimal(cleaned)
            else:
                num = decimal.Decimal(str(value))

            int_val = int(round(num))
            abs_val = abs(int_val)
            formatted = f"{abs_val:,}".replace(",", ".")
            if int_val > 0:
                sign = "+"
            elif int_val < 0:
                sign = "-"
            else:
                sign = ""
            formatted = f"{sign}{formatted}"
        except (ValueError, TypeError, decimal.InvalidOperation):
            formatted = str(value)

    if symbol:
        return f"{formatted} {symbol}".strip()
    return formatted


@register.filter(name="vnd_clean")
def vnd_clean(value):
    """
    Format a number with thousands separator dot (.) without currency symbol.
    Example: 30000 -> "30.000"
    """
    return vnd(value, symbol="")
