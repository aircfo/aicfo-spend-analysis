"""Names and amounts as the engine's own sentences may show them.

An AI agent reads what the engine writes, and some of it starts in files a stranger can
drop. So a sentence takes at most one name from a file, and only a short plain one; anything
else is replaced by plain words. A model is named only from the fixed table here.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from aicfo_spend.months import Month

MOST_NAME_CHARACTERS = 40
# Up to four words of letters, digits and a few marks: enough for "Amara O'Dell-Smith" or
# "prod-support-bot", and nothing that reads as a sentence, markup or a web address.
SHORT_NAME = re.compile(r"^[A-Za-z0-9._'&/-]{1,40}( [A-Za-z0-9._'&/-]{1,40}){0,3}$")

OTHER_MODELS = "Other models"
MODEL_FAMILIES = ("opus", "sonnet", "haiku", "fable")
# A dated or "latest" release of a model is the same model to a reader.
MODEL_SUFFIX = re.compile(r"-(\d{8}|latest)$")
MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
               "October", "November", "December")

VENDOR_LABELS = {"anthropic": "Claude", "openai": "ChatGPT"}
SEAT_ADMINS = {"anthropic": "claude.ai admin", "openai": "ChatGPT admin"}
OTHER_SEAT_ADMIN = "Seat admin"


def _model_table() -> dict[str, str]:
    """Every Claude model id the engine will name, written both ways vendors have written them:
    claude-opus-5-5 and claude-3-5-sonnet."""
    table: dict[str, str] = {}
    for family in MODEL_FAMILIES:
        for major in range(3, 10):
            label = f"{family.title()} {major}"
            table[f"claude-{family}-{major}"] = label
            table[f"claude-{major}-{family}"] = label
            for minor in range(0, 10):
                label = f"{family.title()} {major}.{minor}"
                table[f"claude-{family}-{major}-{minor}"] = label
                table[f"claude-{major}-{minor}-{family}"] = label
    return table


MODEL_LABELS = _model_table()


def model_label(model: str) -> str:
    """The model's friendly name, or "Other models" for any name the table doesn't hold."""
    return MODEL_LABELS.get(MODEL_SUFFIX.sub("", model.strip().lower()), OTHER_MODELS)


def short_name(name: str, otherwise: str) -> str:
    """The name if it's short and plain enough to sit in a sentence, else the plain words given."""
    cleaned = name.strip()
    if len(cleaned) <= MOST_NAME_CHARACTERS and SHORT_NAME.fullmatch(cleaned):
        return cleaned
    return otherwise


def vendor_label(vendor: str) -> str:
    return VENDOR_LABELS.get(vendor, short_name(vendor.title(), "Another vendor"))


def seat_label(vendor: str, seat_type: str) -> str:
    """"Claude Premium", "ChatGPT Business"."""
    return f"{vendor_label(vendor)} {short_name(seat_type.title(), 'seat')}"


def month_name(month: Month) -> str:
    return MONTH_NAMES[month.number - 1]


def short_day(day: date) -> str:
    """"Oct 31", as the page writes dates."""
    return f"{MONTH_NAMES[day.month - 1][:3]} {day.day}"


def whole_dollars(amount: Decimal) -> str:
    """"$1,463": the page shows whole dollars, and so do the sentences on it."""
    return f"${abs(amount).quantize(Decimal(1), ROUND_HALF_UP):,}"


def cents_as_dollars(cents: int) -> str:
    return whole_dollars(Decimal(cents) / 100)


def counted(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"
