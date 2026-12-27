"""The Sandbox page offers only starting amounts that the server accepts."""

import re
from pathlib import Path

import pytest

from blueprints.sandbox import validate_config

_PAGE = Path(__file__).parents[1] / "frontend/src/pages/Sandbox.tsx"


def _offered() -> list[str]:
    choices = re.search(r"CAPITAL_OPTIONS = \[(.*?)\n\]", _PAGE.read_text(encoding="utf-8"), re.S)
    assert choices is not None
    return re.findall(r"value: '(\d+)'", choices.group(1))


def test_every_amount_on_the_page_can_be_saved() -> None:
    offered = _offered()
    assert "200000" in offered
    assert {
        value: validate_config("starting_capital", value) for value in offered
    } == dict.fromkeys(offered)


@pytest.mark.parametrize("value", ["150000", "0", "-100000"])
def test_any_other_amount_is_refused(value: str) -> None:
    assert validate_config("starting_capital", value)
