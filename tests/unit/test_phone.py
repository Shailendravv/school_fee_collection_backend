import pytest

from app.schemas.students import mask_phone, normalise_phone


@pytest.mark.parametrize(
    "written",
    ["9812345621", "98123 45621", "+91 98123-45621", "919812345621", "09812345621"],
)
def test_indian_numbers_are_stored_one_way(written: str) -> None:
    assert normalise_phone(written) == "+919812345621"


def test_another_countrys_number_is_kept() -> None:
    assert normalise_phone("+971501234567") == "+971501234567"


@pytest.mark.parametrize("written", ["12345", "abcdefghij", "98123456789012345"])
def test_other_text_is_refused(written: str) -> None:
    with pytest.raises(ValueError, match="phone"):
        normalise_phone(written)


def test_a_masked_number_shows_only_its_ends() -> None:
    assert mask_phone("+919812345621") == "98xxxxxx21"
    assert mask_phone(None) is None
