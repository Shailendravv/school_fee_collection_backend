from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, BeforeValidator, Field


def _text_only(value: object) -> object:
    if not isinstance(value, str | Decimal):
        raise ValueError('Send money as a string, such as "1000.00"')
    return value


# Decimal in, "1000.00" out. A JSON number is refused: it would pass through a float.
Money = Annotated[
    Decimal,
    Field(ge=0, max_digits=12, decimal_places=2),
    BeforeValidator(_text_only),
    AfterValidator(lambda value: value.quantize(Decimal("0.01"))),
]

# The closed list used by both students and fee structures: billing matches them exactly.
Category = Literal["general", "scholarship", "sibling", "staff_ward"]
