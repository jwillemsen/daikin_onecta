"""Test the Lokalise translation sync script."""

import json
from pathlib import Path
import shutil

import pytest

from scripts import lokalise_translations


def test_en_json_matches_strings_json() -> None:
    """en.json is the Lokalise source, so it must match strings.json."""
    assert lokalise_translations.check_source() == []


def test_merge_keeps_only_valid_translations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stale keys, key references and broken placeholders are not merged."""
    translations = tmp_path / "translations"
    shutil.copytree(lokalise_translations.TRANSLATIONS, translations)
    monkeypatch.setattr(lokalise_translations, "TRANSLATIONS", translations)
    english = (translations / "en.json").read_text()
    current = json.loads((translations / "nl.json").read_text())

    download = tmp_path / "download"
    download.mkdir()
    (download / "en.json").write_text(json.dumps({"stale": "Stale"}))
    (download / "nl.json").write_text(
        json.dumps(
            {
                "config": {
                    "abort": {
                        "already_configured": "Account is al geconfigureerd",
                        "wrong_account": "[%key:common::config_flow::abort::x%]",
                    },
                    "create_entry": {"default": "Succesvol geauthenticeerd"},
                    "step": {"reauth_confirm": {"title": "Verlopen voor {naam}"}},
                },
                "entity": {"sensor": {"onoffmode": {"name": "Aan/uit-modus"}}},
            }
        )
    )

    lokalise_translations.merge(download)

    assert (translations / "en.json").read_text() == english
    merged = json.loads((translations / "nl.json").read_text())
    assert merged["config"]["create_entry"]["default"] == "Succesvol geauthenticeerd"
    assert (
        merged["config"]["abort"]["already_configured"]
        == "Account is al geconfigureerd"
    )
    assert (
        merged["config"]["abort"]["wrong_account"]
        == current["config"]["abort"]["wrong_account"]
    )
    assert (
        merged["config"]["step"]["reauth_confirm"]["title"]
        == current["config"]["step"]["reauth_confirm"]["title"]
    )
    assert "onoffmode" not in merged["entity"]["sensor"]


def test_merge_is_a_no_op_for_repository_translations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Merging the committed files back changes nothing."""
    translations = tmp_path / "translations"
    shutil.copytree(lokalise_translations.TRANSLATIONS, translations)
    monkeypatch.setattr(lokalise_translations, "TRANSLATIONS", translations)

    lokalise_translations.merge(lokalise_translations.TRANSLATIONS)

    for path in lokalise_translations.TRANSLATIONS.glob("*.json"):
        assert (translations / path.name).read_text() == path.read_text()
