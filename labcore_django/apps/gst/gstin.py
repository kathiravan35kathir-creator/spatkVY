"""GSTIN format and check-digit validation."""
import re

from django.core.exceptions import ValidationError

from .states import STATES

PATTERN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def check_digit(first14: str) -> str:
    """GSTN check character: weights 1, 2 alternating, base-36 digit sum."""
    total = 0
    for i, char in enumerate(first14):
        product = CHARS.index(char) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return CHARS[(36 - total % 36) % 36]


def is_valid(value: str) -> bool:
    value = (value or "").strip().upper()
    return bool(PATTERN.match(value)) and value[:2] in STATES and check_digit(value[:14]) == value[14]


def validate_gstin(value: str):
    """Django validator: format, known state code and check digit."""
    value = (value or "").strip().upper()
    if not value:
        return
    if not PATTERN.match(value):
        raise ValidationError("Enter a valid 15-character GSTIN (e.g. 33AAAAA0000A1Z5).")
    if value[:2] not in STATES:
        raise ValidationError("The first two digits of the GSTIN are not a valid state code.")
    if check_digit(value[:14]) != value[14]:
        raise ValidationError("This GSTIN's check digit is wrong. Please check the number for a typing mistake.")


def state_of(value: str) -> str:
    value = (value or "").strip().upper()
    return value[:2] if is_valid(value) else ""
