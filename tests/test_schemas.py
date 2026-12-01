import pytest

from takeoff.api.schemas import parse_submit
from takeoff.core.errors import ValidationError


def _submit(**fields):
    payload = {"job_id": "v-1", "total_pages": 10}
    payload.update(fields)
    return parse_submit(payload)


@pytest.mark.parametrize("value", [10, "10", 10.0, "10.0"])
def test_whole_number_page_counts_are_accepted(value):
    assert _submit(total_pages=value).total_pages == 10


@pytest.mark.parametrize("field, value", [
    ("total_pages", 3.9),
    ("total_pages", "3.9"),
    ("scale", 48.9),
    ("scale", "48.5"),
])
def test_fractional_values_are_rejected_not_truncated(field, value):
    """Regression: int(float(x)) silently turned 3.9 into 3 and 48.9 into 48."""
    with pytest.raises(ValidationError):
        _submit(**{field: value})


@pytest.mark.parametrize("value", ["Infinity", "-inf", "NaN", float("inf"), float("nan"), "1e400"])
@pytest.mark.parametrize("field", ["total_pages", "scale"])
def test_non_finite_values_raise_validation_error(field, value):
    """Regression: "Infinity" used to escape as an uncaught OverflowError and
    "NaN" as a ValueError from int()."""
    with pytest.raises(ValidationError):
        _submit(**{field: value})


@pytest.mark.parametrize("value", ["ten", "", None, [10], {}])
def test_non_numeric_page_counts_are_rejected(value):
    with pytest.raises(ValidationError):
        _submit(total_pages=value)
