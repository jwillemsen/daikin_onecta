"""Test that climate modes shown in the UI have icons."""

import json
from pathlib import Path

from homeassistant.components import climate
from homeassistant.components.climate import DOMAIN as CLIMATE_DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.daikin_onecta.const import CLIMATE_ENTITY_DESCRIPTIONS

from .platform_helpers import _async_setup_fixture
from .test_platform_snapshots import FIXTURES

INTEGRATION_ICONS = json.loads(
    (
        Path(__file__).parent.parent
        / "custom_components"
        / "daikin_onecta"
        / "icons.json"
    ).read_text(encoding="utf-8")
)["entity"]["climate"]
DEFAULT_ICONS = json.loads(
    (Path(climate.__file__).parent / "icons.json").read_text(encoding="utf-8")
)["entity_component"]["_"]["state_attributes"]

# Climate attributes listing the modes that tile features show as icons.
MODE_ATTRIBUTES = {
    "fan_modes": "fan_mode",
    "preset_modes": "preset_mode",
    "swing_horizontal_modes": "swing_horizontal_mode",
    "swing_modes": "swing_mode",
}


def test_every_climate_translation_key_has_icons() -> None:
    """Each kind of climate entity has the integration's mode icons."""
    assert {
        description.translation_key
        for description in CLIMATE_ENTITY_DESCRIPTIONS.values()
    } == set(INTEGRATION_ICONS)


@pytest.mark.parametrize("fixture", FIXTURES)
async def test_climate_modes_have_icons(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    fixture: str,
) -> None:
    """Every fan, swing and preset mode has an icon, so no mode shows a dot."""
    await _async_setup_fixture(hass, config_entry, fixture)

    missing: list[str] = []
    for entry in er.async_entries_for_config_entry(
        entity_registry, config_entry.entry_id
    ):
        if (
            entry.domain != CLIMATE_DOMAIN
            or (state := hass.states.get(entry.entity_id)) is None
        ):
            continue
        integration_icons = INTEGRATION_ICONS[entry.translation_key]["state_attributes"]
        for list_attribute, attribute in MODE_ATTRIBUTES.items():
            icons = {
                **DEFAULT_ICONS.get(attribute, {}).get("state", {}),
                **integration_icons.get(attribute, {}).get("state", {}),
            }
            missing.extend(
                f"{entry.entity_id} {attribute}={mode}"
                for mode in state.attributes.get(list_attribute) or []
                if mode not in icons
            )
    assert missing == []
