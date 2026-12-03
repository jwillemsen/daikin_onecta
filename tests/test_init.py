"""Test Daikin Onecta setup."""

from copy import deepcopy
from datetime import timedelta
import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

from daikin_onecta import GatewayDevice, Site
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker
from pytest_homeassistant.typing import WebSocketGenerator

from custom_components.daikin_onecta.const import DOMAIN

from .conftest import MockOnectaClient
from .platform_helpers import _async_setup_fixture, _load_gateway_devices

GATEWAY_DEVICES_URL = "https://api.onecta.daikineurope.com/v1/gateway-devices"
FIXTURE_PATH = Path(__file__).parent / "fixtures" / "issue_841_gateway_devices.json"
_ALTHERMA_DOMESTIC_HOT_WATER_CHILD_IDENTIFIER = (
    DOMAIN,
    "00000000-0000-4000-8000-000000000105_domesticHotWaterTank",
)


def test_runtime_translations_are_self_contained() -> None:
    """Keep custom-component translations independent of core references."""
    translations = Path("custom_components/daikin_onecta/translations")
    # Home Assistant translates these through its own translation domain
    untranslated_common_abort_keys = {
        "already_in_progress",
        "authorize_url_timeout",
        "no_url_available",
        "oauth_error",
        "oauth_failed",
        "oauth_implementation_unavailable",
        "oauth_timeout",
        "oauth_unauthorized",
        "reauth_successful",
        "single_instance_allowed",
        "user_rejected_authorize",
    }
    for path in translations.glob("*.json"):
        content = path.read_text()
        data = json.loads(content)
        assert "[%key:" not in content
        assert "roomtemperature" not in data.get("entity", {}).get("climate", {})
        for climate_translation in data.get("entity", {}).get("climate", {}).values():
            state_attributes = climate_translation.get("state_attributes", {})
            for swing_attribute in ("swing_horizontal_mode", "swing_mode"):
                swing_states = state_attributes.get(swing_attribute, {}).get(
                    "state", {}
                )
                assert "stop" not in swing_states
                assert "swing" not in swing_states
        if path.name == "en.json":
            assert data["config"]["abort"]["missing_configuration"] == (
                "The component is not configured. Please follow the documentation."
            )
            assert "homekit_fan_mode_aliases" in data["options"]["step"]["init"]["data"]
            for climate_translation in data["entity"]["climate"].values():
                state_attributes = climate_translation.get("state_attributes", {})
                for swing_attribute in ("swing_horizontal_mode", "swing_mode"):
                    assert {"off", "on"} <= state_attributes[swing_attribute][
                        "state"
                    ].keys()
        else:
            assert not untranslated_common_abort_keys.intersection(
                data.get("config", {}).get("abort", {})
            )


@pytest.mark.parametrize(
    ("language", "swing_attribute", "off_label", "on_label"),
    [
        pytest.param(
            "it",
            "swing_mode",
            "Oscillazione disattivata",
            "Oscillazione",
            id="italian-vertical",
        ),
        pytest.param(
            "it",
            "swing_horizontal_mode",
            "Oscillazione disattivata",
            "Oscillazione",
            id="italian-horizontal",
        ),
        pytest.param("nl", "swing_mode", "Stop", "Zwenken", id="dutch-vertical"),
        pytest.param(
            "nl",
            "swing_horizontal_mode",
            "Stop",
            "Zwenken",
            id="dutch-horizontal",
        ),
    ],
)
def test_swing_translation_key_migration_preserves_localized_labels(
    language: str, swing_attribute: str, off_label: str, on_label: str
) -> None:
    """Keep existing swing translations under the HA state keys."""
    translations = json.loads(
        Path(
            f"custom_components/daikin_onecta/translations/{language}.json"
        ).read_text()
    )
    state_attributes = translations["entity"]["climate"]["room_temperature"][
        "state_attributes"
    ]
    states = state_attributes[swing_attribute]["state"]
    assert states["off"] == off_label
    assert states["on"] == on_label


async def test_unload_config_entry_cancels_post_write_refresh(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Cancel a pending post-write refresh when unloading the entry."""
    await _async_setup_fixture(hass, config_entry, "minimal_data")
    coordinator = config_entry.runtime_data
    coordinator.schedule_post_write_refresh()
    mock_onecta_client.get_gateway_devices.reset_mock()

    assert config_entry.state is ConfigEntryState.LOADED
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.NOT_LOADED

    freezer.tick(timedelta(seconds=31))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    mock_onecta_client.get_gateway_devices.assert_not_awaited()


async def test_polling_options_reschedule_existing_timer(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Apply a changed polling interval to the already scheduled refresh."""
    await _async_setup_fixture(hass, config_entry, "minimal_data")
    coordinator = config_entry.runtime_data
    previous_interval = coordinator.update_interval
    assert previous_interval is not None
    mock_onecta_client.get_gateway_devices.reset_mock()

    hass.config_entries.async_update_entry(
        config_entry,
        options={
            "high_scan_interval": 60,
            "low_scan_interval": 60,
            "high_scan_start": "07:00:00",
            "low_scan_start": "07:00:00",
        },
    )
    await hass.async_block_till_done()

    assert coordinator.update_interval == timedelta(hours=1)
    mock_onecta_client.get_gateway_devices.assert_not_awaited()

    freezer.tick(previous_interval)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    mock_onecta_client.get_gateway_devices.assert_not_awaited()

    freezer.tick(timedelta(hours=1) - previous_interval)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    mock_onecta_client.get_gateway_devices.assert_awaited_once_with()


async def test_post_write_cooldown_option_reschedules_existing_timer(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Apply a changed post-write cooldown without an immediate cloud request."""
    await _async_setup_fixture(hass, config_entry, "minimal_data")
    coordinator = config_entry.runtime_data
    assert await coordinator.async_execute_command(
        lambda client: client.patch_characteristic("gateway", "point", "power", "on")
    )
    coordinator.schedule_post_write_refresh()
    mock_onecta_client.get_gateway_devices.reset_mock()

    freezer.tick(timedelta(seconds=5))
    hass.config_entries.async_update_entry(
        config_entry,
        options={"scan_ignore": 10},
    )
    await hass.async_block_till_done()

    mock_onecta_client.get_gateway_devices.assert_not_awaited()
    freezer.tick(timedelta(seconds=4))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    mock_onecta_client.get_gateway_devices.assert_not_awaited()

    freezer.tick(timedelta(seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    mock_onecta_client.get_gateway_devices.assert_awaited_once_with()


async def test_setup_with_gateway_missing_management_points(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Set up successfully when Daikin omits a gateway's management points."""
    gateway_devices = json.loads(FIXTURE_PATH.read_text())
    aioclient_mock.get(GATEWAY_DEVICES_URL, json=gateway_devices)

    with (
        patch(
            "homeassistant.helpers.config_entry_oauth2_flow."
            "async_get_config_entry_implementation",
            return_value=MagicMock(),
        ),
    ):
        assert await hass.config_entries.async_setup(config_entry.entry_id)

    await hass.async_block_till_done()

    assert len(config_entry.runtime_data.data) == 1
    device = config_entry.runtime_data.data["test-altherma-gateway"]
    assert device.available
    assert device.device.management_points == []


def _get_domestic_hot_water_tank_child(
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> dr.AnyDeviceEntry:
    """Return the registered domestic-hot-water management-point device."""
    identifier = _ALTHERMA_DOMESTIC_HOT_WATER_CHILD_IDENTIFIER
    child = device_registry.async_get_device_by_identifier(
        identifier, config_entry.entry_id
    ) or device_registry.async_get_child_device_by_identifier(
        identifier, config_entry.entry_id
    )
    assert child is not None
    return child


async def _async_poll(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Run the next scheduled coordinator poll."""
    assert config_entry.runtime_data.update_interval is not None
    freezer.tick(config_entry.runtime_data.update_interval)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def _async_remove_device(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    device: dr.DeviceEntry,
) -> dict[str, Any]:
    """Remove a registry device through Home Assistant's websocket API."""
    assert await async_setup_component(hass, "config", {})
    client = await hass_ws_client(hass)
    return await client.remove_device(device.id)


async def test_setup_with_gateway_missing_cloud_connection(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Keep other gateways working when one lacks its cloud connection state."""
    cloud_data = json.loads((FIXTURE_PATH.parent / "dry2.json").read_text())
    del cloud_data[0]["isCloudConnectionUp"]
    gateways = [GatewayDevice.from_dict(device) for device in cloud_data]

    await _async_setup_fixture(hass, config_entry, "dry2", gateway_devices=gateways)

    assert config_entry.state is ConfigEntryState.LOADED
    devices = config_entry.runtime_data.data
    assert [devices[gateway.id].available for gateway in gateways] == [
        False,
        *[True] * (len(gateways) - 1),
    ]
    climate_states = [state.state for state in hass.states.async_all(Platform.CLIMATE)]
    assert climate_states.count(STATE_UNAVAILABLE) == 1
    assert len(climate_states) == len(gateways)


async def test_remove_management_point_device_still_present(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """Prevent removing a child whose management point is still in the cloud."""
    await _async_setup_fixture(hass, config_entry, "altherma")
    child = _get_domestic_hot_water_tank_child(config_entry, device_registry)

    response = await _async_remove_device(hass, hass_ws_client, child)

    assert not response["success"]
    assert device_registry.async_get(child.id) is not None


async def test_remove_management_point_device_gateway_gone(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    hass_ws_client: WebSocketGenerator,
    freezer: FrozenDateTimeFactory,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Allow removing a child after its gateway disappears from the cloud."""
    await _async_setup_fixture(hass, config_entry, "altherma")
    child = _get_domestic_hot_water_tank_child(config_entry, device_registry)
    mock_onecta_client.get_gateway_devices.return_value = []
    await _async_poll(hass, config_entry, freezer)
    mock_onecta_client.get_sites.return_value = [
        Site(id="site", gateway_device_ids=["other-gateway"])
    ]

    response = await _async_remove_device(hass, hass_ws_client, child)

    assert response["success"]
    assert device_registry.async_get(child.id) is None


async def test_remove_device_refuses_replaced_coordinator(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    hass_ws_client: WebSocketGenerator,
    freezer: FrozenDateTimeFactory,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Refuse removal when the config entry reloads during the Sites request."""
    await _async_setup_fixture(hass, config_entry, "altherma")
    child = _get_domestic_hot_water_tank_child(config_entry, device_registry)
    original_coordinator = config_entry.runtime_data
    mock_onecta_client.get_gateway_devices.return_value = []
    await _async_poll(hass, config_entry, freezer)

    async def replace_coordinator() -> list[Site]:
        config_entry.runtime_data = MagicMock()
        return [Site(id="site", gateway_device_ids=["other-gateway"])]

    mock_onecta_client.get_sites.side_effect = replace_coordinator
    try:
        response = await _async_remove_device(hass, hass_ws_client, child)
    finally:
        config_entry.runtime_data = original_coordinator

    assert not response["success"]
    assert device_registry.async_get(child.id) is not None


async def test_remove_management_point_device_management_point_gone(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
    hass_ws_client: WebSocketGenerator,
    freezer: FrozenDateTimeFactory,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Remove a child whose point and all enabled entities disappeared."""
    await _async_setup_fixture(hass, config_entry, "altherma")
    child = _get_domestic_hot_water_tank_child(config_entry, device_registry)
    child_entities = er.async_entries_for_device(entity_registry, child.id)
    assert child_entities
    for entity_entry in child_entities:
        entity_registry.async_update_entity(
            entity_entry.entity_id,
            disabled_by=er.RegistryEntryDisabler.USER,
        )
    updated_devices = _load_gateway_devices("altherma")
    updated_devices[0].management_points = [
        point
        for point in updated_devices[0].management_points
        if point.management_point_type != "domesticHotWaterTank"
    ]
    mock_onecta_client.get_gateway_devices.return_value = updated_devices
    await _async_poll(hass, config_entry, freezer)

    response = await _async_remove_device(hass, hass_ws_client, child)

    assert response["success"]
    assert device_registry.async_get(child.id) is None


async def test_removed_management_point_entities_are_added_again(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
    hass_ws_client: WebSocketGenerator,
    freezer: FrozenDateTimeFactory,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Re-add entities after a removed management point returns to the cloud."""
    await _async_setup_fixture(hass, config_entry, "altherma")
    coordinator = config_entry.runtime_data
    gateway_id, device = next(iter(coordinator.data.items()))
    point = next(
        point
        for point in device.device.management_points
        if point.management_point_type == "domesticHotWaterTank"
    )
    embedded_id = point.embedded_id
    child = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"{gateway_id}_{embedded_id}"), config_entry.entry_id
    ) or device_registry.async_get_child_device_by_identifier(
        (DOMAIN, f"{gateway_id}_{embedded_id}"), config_entry.entry_id
    )
    assert child is not None
    entity_unique_ids = {
        entry.unique_id
        for entry in er.async_entries_for_device(entity_registry, child.id)
    }
    assert entity_unique_ids

    original_devices = _load_gateway_devices("altherma")
    missing_devices = deepcopy(original_devices)
    missing_devices[0].management_points = [
        management_point
        for management_point in missing_devices[0].management_points
        if management_point.embedded_id != embedded_id
    ]
    mock_onecta_client.get_gateway_devices.return_value = missing_devices
    await _async_poll(hass, config_entry, freezer)

    response = await _async_remove_device(hass, hass_ws_client, child)
    assert response["success"]
    assert not er.async_entries_for_device(entity_registry, child.id)

    mock_onecta_client.get_gateway_devices.return_value = original_devices
    await _async_poll(hass, config_entry, freezer)

    new_unique_ids = {
        entry.unique_id
        for entry in er.async_entries_for_config_entry(
            entity_registry, config_entry.entry_id
        )
    }
    assert entity_unique_ids <= new_unique_ids


async def test_remove_management_point_device_after_failed_poll(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """Refuse child removal if the latest cloud poll failed."""
    await _async_setup_fixture(hass, config_entry, "altherma")
    child = _get_domestic_hot_water_tank_child(config_entry, device_registry)
    assert await async_setup_component(hass, "config", {})
    client = await hass_ws_client(hass)
    device = next(iter(config_entry.runtime_data.data.values()))
    device.device.management_points = [
        point
        for point in device.device.management_points
        if point.management_point_type != "domesticHotWaterTank"
    ]
    config_entry.runtime_data.last_update_success = False

    response = await client.remove_device(child.id)

    assert not response["success"]
    assert device_registry.async_get(child.id) is not None
