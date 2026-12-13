import re


def normalise_za_mobile(number: str | None) -> str | None:
    """Store numbers in one format (+27...) so lookups match.

    "082 123 4567", "0821234567" and "+27 82 123 4567" all become "+27821234567".
    """
    if not number:
        return None
    digits = re.sub(r"[^\d+]", "", number)
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    if digits.startswith("0") and len(digits) == 10:
        digits = "+27" + digits[1:]
    if digits.startswith("27") and len(digits) == 11:
        digits = "+" + digits
    return digits
