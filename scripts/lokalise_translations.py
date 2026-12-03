"""Validate and merge translations exchanged with Lokalise.

strings.json is the source of truth and en.json is the source language for
Lokalise. Lokalise may still hold keys that were removed from strings.json and
values with unresolved ``[%key:...]`` references, which Home Assistant does not
resolve for custom integrations, so nothing downloaded is trusted blindly.

Usage:
    python scripts/lokalise_translations.py check
    python scripts/lokalise_translations.py merge <download_dir>
"""

import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent.parent
INTEGRATION = ROOT / "custom_components" / "daikin_onecta"
STRINGS = INTEGRATION / "strings.json"
TRANSLATIONS = INTEGRATION / "translations"
SOURCE_LANGUAGE = "en"
KEY_REFERENCE = "[%key:"
PLACEHOLDER = re.compile(r"\{(\w+)\}")

type Flat = dict[tuple[str, ...], str]


def flatten(data: dict, prefix: tuple[str, ...] = ()) -> Flat:
    """Return the leaf strings of a translation tree keyed by path."""
    result: Flat = {}
    for key, value in data.items():
        path = (*prefix, key)
        if isinstance(value, dict):
            result.update(flatten(value, path))
        elif isinstance(value, str):
            result[path] = value
    return result


def unflatten(flat: Flat) -> dict:
    """Return a translation tree for flattened leaf strings."""
    result: dict = {}
    for path, value in flat.items():
        node = result
        for key in path[:-1]:
            node = node.setdefault(key, {})
        node[path[-1]] = value
    return result


def load(path: Path) -> Flat:
    """Return the flattened translations in a file."""
    return flatten(json.loads(path.read_text(encoding="utf-8")))


def check_source() -> list[str]:
    """Return the differences between en.json and strings.json."""
    strings = load(STRINGS)
    english = load(TRANSLATIONS / f"{SOURCE_LANGUAGE}.json")
    errors = [
        f"missing in en.json: {'.'.join(path)}"
        for path in strings.keys() - english.keys()
    ]
    errors += [
        f"not in strings.json: {'.'.join(path)}"
        for path in english.keys() - strings.keys()
    ]
    for path, value in english.items():
        name = ".".join(path)
        if KEY_REFERENCE in value:
            errors.append(f"unresolved reference in en.json: {name}")
        elif (source := strings.get(path)) is not None and (
            KEY_REFERENCE not in source and value != source
        ):
            errors.append(f"en.json differs from strings.json: {name}")
    return sorted(errors)


def is_valid_translation(path: tuple[str, ...], value: str, english: Flat) -> bool:
    """Return whether a downloaded translation may be stored."""
    if path not in english or not value or KEY_REFERENCE in value:
        return False
    return set(PLACEHOLDER.findall(value)) == set(PLACEHOLDER.findall(english[path]))


def merge(download_dir: Path) -> None:
    """Merge valid downloaded translations into the repository files."""
    english = load(TRANSLATIONS / f"{SOURCE_LANGUAGE}.json")
    for downloaded in sorted(download_dir.glob("*.json")):
        if downloaded.stem == SOURCE_LANGUAGE:
            continue
        target = TRANSLATIONS / downloaded.name
        current = load(target) if target.exists() else {}
        incoming = load(downloaded)
        valid_incoming = {
            path: value
            for path, value in incoming.items()
            if is_valid_translation(path, value, english)
        }
        if skipped := len(incoming) - len(valid_incoming):
            sys.stdout.write(
                f"{downloaded.name}: skipped {skipped} invalid or stale keys\n"
            )
        merged = {
            path: value
            for path, value in current.items()
            if is_valid_translation(path, value, english)
        } | valid_incoming
        if not merged:
            continue
        target.write_text(
            json.dumps(unflatten(merged), indent=2, ensure_ascii=False, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )


def exit_if_source_differs() -> None:
    """Exit with the differences when en.json does not match strings.json."""
    if errors := check_source():
        sys.stderr.write(
            "en.json does not match strings.json:\n"
            + "".join(f"  {error}\n" for error in errors)
        )
        sys.exit(1)


def main() -> None:
    """Run the requested command."""
    match sys.argv[1:]:
        case ["check"]:
            exit_if_source_differs()
            sys.stdout.write("en.json matches strings.json\n")
        case ["merge", download_dir]:
            exit_if_source_differs()
            merge(Path(download_dir))
        case _:
            sys.stderr.write(f"{__doc__}\n")
            sys.exit(2)


if __name__ == "__main__":
    main()
