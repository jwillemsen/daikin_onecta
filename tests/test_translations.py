"""Test the translation files."""

import json
from pathlib import Path

INTEGRATION = (
    Path(__file__).resolve().parent.parent / "custom_components" / "daikin_onecta"
)
KEY_REFERENCE = "[%key:"


def _flatten(data: dict, prefix: tuple[str, ...] = ()) -> dict[tuple[str, ...], str]:
    """Return the leaf strings of a translation tree keyed by path."""
    result: dict[tuple[str, ...], str] = {}
    for key, value in data.items():
        path = (*prefix, key)
        if isinstance(value, dict):
            result.update(_flatten(value, path))
        elif isinstance(value, str):
            result[path] = value
    return result


def _load(path: Path) -> dict[tuple[str, ...], str]:
    """Return the flattened translations in a file."""
    return _flatten(json.loads(path.read_text(encoding="utf-8")))


def test_en_json_matches_strings_json() -> None:
    """en.json must match strings.json, with key references resolved.

    Home Assistant does not resolve ``[%key:...]`` references for custom
    integrations, so en.json has to contain the resolved text.
    """
    strings = _load(INTEGRATION / "strings.json")
    english = _load(INTEGRATION / "translations" / "en.json")

    assert strings.keys() == english.keys()
    for path, value in english.items():
        assert KEY_REFERENCE not in value, ".".join(path)
        if KEY_REFERENCE not in strings[path]:
            assert value == strings[path], ".".join(path)
