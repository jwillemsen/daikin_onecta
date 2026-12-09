"""Test migrations from earlier Daikin Onecta custom releases."""

from copy import deepcopy
import json
from unittest.mock import MagicMock, patch

from daikin_onecta.models import GatewayDevice
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
    label_registry as lr,
)
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.daikin_onecta import async_migrate_entry
from custom_components.daikin_onecta.const import (
    CONFIG_ENTRY_MINOR_VERSION,
    DOMAIN,
    LEAVING_WATER_OFFSET,
)
from custom_components.daikin_onecta.device import DaikinOnectaDevice
from custom_components.daikin_onecta.migration import (
    migrate_legacy_registry_entries,
    remove_obsolete_v5_devices,
)
from custom_components.daikin_onecta.utils import management_point_unique_id

from .conftest import FAKE_ACCESS_TOKEN, MockOnectaClient
from .platform_helpers import (
    _FIXTURE_PATH as FIXTURE_PATH,
    _async_setup_fixture,
    _load_gateway_devices,
)


async def test_migrate_account_entities_to_shared_unique_ids(
    hass: HomeAssistant,
) -> None:
    """Keep one refresh button and rate-limit sensor for the whole account."""
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        data={"token": {"access_token": FAKE_ACCESS_TOKEN}},
        version=1,
        minor_version=1,
    )
    config_entry.add_to_hass(hass)
    registry = er.async_get(hass)
    gateway_button = registry.async_get_or_create(
        "button", DOMAIN, "gateway-a_refresh", config_entry=config_entry
    )
    duplicate_button = registry.async_get_or_create(
        "button", DOMAIN, "gateway-b_refresh", config_entry=config_entry
    )
    gateway_sensor = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        "gateway-a_limitsensor_remaining_day",
        config_entry=config_entry,
    )
    duplicate_sensor = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        "gateway-b_rate_limit_remaining_day",
        config_entry=config_entry,
    )

    assert await async_migrate_entry(hass, config_entry)

    assert config_entry.unique_id == "1234567890"
    assert config_entry.minor_version == 4
    assert registry.async_get(gateway_button.entity_id).unique_id == (
        "1234567890_refresh"
    )
    assert registry.async_get(duplicate_button.entity_id) is None
    assert registry.async_get(gateway_sensor.entity_id).unique_id == (
        "1234567890_rate_limit_remaining_day"
    )
    assert registry.async_get(duplicate_sensor.entity_id) is None


async def test_migrate_account_entities_keeps_enabled_entry(
    hass: HomeAssistant,
) -> None:
    """Keep the account entity the user enabled on one of several gateways."""
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        data={"token": {"access_token": FAKE_ACCESS_TOKEN}},
        version=1,
        minor_version=1,
    )
    config_entry.add_to_hass(hass)
    registry = er.async_get(hass)
    disabled_sensor = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        "gateway-a_rate_limit_remaining_day",
        config_entry=config_entry,
        suggested_object_id="0_gateway_ratelimit_remaining_day",
        disabled_by=er.RegistryEntryDisabler.INTEGRATION,
    )
    enabled_sensor = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        "gateway-b_rate_limit_remaining_day",
        config_entry=config_entry,
        suggested_object_id="1_gateway_ratelimit_remaining_day",
    )
    assert disabled_sensor.entity_id < enabled_sensor.entity_id

    assert await async_migrate_entry(hass, config_entry)

    migrated = registry.async_get(enabled_sensor.entity_id)
    assert migrated is not None
    assert migrated.unique_id == "1234567890_rate_limit_remaining_day"
    assert migrated.disabled_by is None
    assert registry.async_get(disabled_sensor.entity_id) is None


async def test_migration_rejects_token_without_account_id(
    hass: HomeAssistant,
) -> None:
    """Reject migration when the stored token cannot identify an account."""
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        data={"token": {"access_token": "invalid"}},
        version=1,
        minor_version=1,
    )
    config_entry.add_to_hass(hass)

    assert not await async_migrate_entry(hass, config_entry)
    assert config_entry.minor_version == 1


async def test_migrate_legacy_management_point_registry_entries(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Preserve device and entity registry entries while adopting v6 IDs."""
    gateway = _load_gateway_devices("minimal_data")[0]
    point = gateway.management_points_by_type("climateControl")[0]
    device = DaikinOnectaDevice(gateway)
    old_device_identifier = (DOMAIN, f"{gateway.id}{point.embedded_id}")
    device_entry = device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={old_device_identifier},
    )
    old_unique_id = f"{gateway.id}_{point.management_point_type}_None_onOffMode"
    entity_entry = entity_registry.async_get_or_create(
        "sensor", DOMAIN, old_unique_id, config_entry=config_entry
    )

    migrate_legacy_registry_entries(
        hass,
        config_entry,
        {gateway.id: device},
    )

    migrated_device = device_registry.async_get(device_entry.id)
    assert migrated_device is not None
    assert migrated_device.identifiers == {
        (DOMAIN, management_point_unique_id(gateway.id, point.embedded_id))
    }
    migrated_entity = entity_registry.async_get(entity_entry.entity_id)
    assert migrated_entity is not None
    assert migrated_entity.unique_id == management_point_unique_id(
        gateway.id, point.embedded_id, "onOffMode"
    )


async def test_upgrade_removes_obsolete_firmware_and_offset_entities(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    issue_registry: ir.IssueRegistry,
) -> None:
    """Remove v5 entities replaced or no longer exposed by v6."""
    gateway = _load_gateway_devices("altherma")[0]
    gateway_point = gateway.management_point("gateway")
    climate_point = gateway.management_point("climateControlMainZone")
    assert gateway_point is not None
    assert climate_point is not None
    room_unique_id = management_point_unique_id(
        gateway.id, climate_point.embedded_id, "roomTemperature"
    )
    offset_unique_id = management_point_unique_id(
        gateway.id, climate_point.embedded_id, LEAVING_WATER_OFFSET
    )
    firmware_unique_id = management_point_unique_id(
        gateway.id, gateway_point.embedded_id, "firmware"
    )
    retained = entity_registry.async_get_or_create(
        Platform.CLIMATE,
        DOMAIN,
        room_unique_id,
        config_entry=config_entry,
        suggested_object_id="preserved_room_temperature",
    )
    obsolete_offset = entity_registry.async_get_or_create(
        Platform.CLIMATE,
        DOMAIN,
        offset_unique_id,
        config_entry=config_entry,
    )
    obsolete_firmware = entity_registry.async_get_or_create(
        Platform.UPDATE,
        DOMAIN,
        firmware_unique_id,
        config_entry=config_entry,
    )
    hass.config_entries.async_update_entry(config_entry, minor_version=3)

    await _async_setup_fixture(hass, config_entry, "altherma")

    assert config_entry.minor_version == CONFIG_ENTRY_MINOR_VERSION
    assert (
        entity_registry.async_get_entity_id(Platform.CLIMATE, DOMAIN, room_unique_id)
        == retained.entity_id
    )
    assert entity_registry.async_get(obsolete_offset.entity_id) is None
    assert entity_registry.async_get(obsolete_firmware.entity_id) is None
    assert entity_registry.async_get_entity_id(
        Platform.NUMBER, DOMAIN, offset_unique_id
    )
    # Both were enabled and the zone's climate entity was in use already
    offset_issue = issue_registry.async_get_issue(
        DOMAIN, f"v5_removed_climate_{offset_unique_id}"
    )
    assert offset_issue is not None
    assert offset_issue.translation_key == "climate_target_removed"
    assert offset_issue.config_entry_id == config_entry.entry_id
    assert offset_issue.translation_placeholders == {
        "entity_id": obsolete_offset.entity_id
    }
    # Nothing uses the removed firmware entity, so it is not reported
    assert (
        issue_registry.async_get_issue(
            DOMAIN, f"v5_removed_update_{firmware_unique_id}"
        )
        is None
    )


async def test_upgrade_hands_over_used_climate_entity_id(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    issue_registry: ir.IssueRegistry,
) -> None:
    """Give the zone's disabled climate entity the ID of the one in use (#934)."""
    gateway = _load_gateway_devices("altherma")[0]
    climate_point = gateway.management_point("climateControlMainZone")
    assert climate_point is not None
    room_unique_id = management_point_unique_id(
        gateway.id, climate_point.embedded_id, "roomTemperature"
    )
    offset_unique_id = management_point_unique_id(
        gateway.id, climate_point.embedded_id, LEAVING_WATER_OFFSET
    )
    zone = entity_registry.async_get_or_create(
        Platform.CLIMATE,
        DOMAIN,
        room_unique_id,
        config_entry=config_entry,
        suggested_object_id="altherma_room_temperature",
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    used = entity_registry.async_get_or_create(
        Platform.CLIMATE,
        DOMAIN,
        offset_unique_id,
        config_entry=config_entry,
        suggested_object_id="altherma",
    )
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "id": "offset_up",
                "alias": "Offset up",
                "triggers": {"trigger": "event", "event_type": "test"},
                "actions": {
                    "action": "climate.set_temperature",
                    "target": {"entity_id": used.entity_id},
                    "data": {"temperature": 2},
                },
            },
        },
    )
    assert await async_setup_component(
        hass,
        "script",
        {
            "script": {
                # Targets the entity by its registry ID
                "heat_pump_off": {
                    "alias": "Heat pump off",
                    "sequence": {
                        "action": "climate.set_hvac_mode",
                        "target": {"entity_id": used.id},
                        "data": {"hvac_mode": "off"},
                    },
                }
            }
        },
    )
    hass.config_entries.async_update_entry(config_entry, minor_version=5)

    await _async_setup_fixture(hass, config_entry, "altherma")

    assert entity_registry.async_get(zone.entity_id) is None
    moved = entity_registry.async_get(used.entity_id)
    assert moved is not None
    assert moved.unique_id == room_unique_id
    assert moved.disabled_by is None
    # The registry ID is kept, so actions that target it still resolve
    assert moved.id == used.id
    assert er.async_resolve_entity_id(entity_registry, used.id) == used.entity_id
    assert hass.states.get(used.entity_id) is not None
    assert entity_registry.async_get_entity_id(
        Platform.NUMBER, DOMAIN, offset_unique_id
    )
    issue = issue_registry.async_get_issue(
        DOMAIN, f"v5_removed_climate_{offset_unique_id}"
    )
    assert issue is not None
    assert issue.translation_key == "climate_target_moved_used"
    assert issue.is_persistent
    assert issue.translation_placeholders == {
        "entity_id": "climate.altherma",
        "items": (
            "- [Offset up](/config/automation/edit/offset_up)\n"
            "- [Heat pump off](/config/script/edit/heat_pump_off)"
        ),
    }


async def test_upgrade_creates_missing_zone_climate_with_used_entity_id(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    issue_registry: ir.IssueRegistry,
) -> None:
    """Register the zone's climate entity under the ID of the one in use."""
    gateway = _load_gateway_devices("altherma")[0]
    climate_point = gateway.management_point("climateControlMainZone")
    assert climate_point is not None
    room_unique_id = management_point_unique_id(
        gateway.id, climate_point.embedded_id, "roomTemperature"
    )
    offset_unique_id = management_point_unique_id(
        gateway.id, climate_point.embedded_id, LEAVING_WATER_OFFSET
    )
    entity_registry.async_get_or_create(
        Platform.CLIMATE,
        DOMAIN,
        offset_unique_id,
        config_entry=config_entry,
        suggested_object_id="altherma",
    )
    hass.config_entries.async_update_entry(config_entry, minor_version=5)

    await _async_setup_fixture(hass, config_entry, "altherma")

    assert (
        entity_registry.async_get_entity_id(Platform.CLIMATE, DOMAIN, room_unique_id)
        == "climate.altherma"
    )
    assert hass.states.get("climate.altherma") is not None
    issue = issue_registry.async_get_issue(
        DOMAIN, f"v5_removed_climate_{offset_unique_id}"
    )
    assert issue is not None
    assert issue.translation_key == "climate_target_moved"


async def test_upgrade_enables_recreated_zone_climate_with_used_entity_id(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Override a restored deleted entry and the new-entity preference."""
    hass.config_entries.async_update_entry(config_entry, pref_disable_new_entities=True)
    gateway = _load_gateway_devices("altherma")[0]
    climate_point = gateway.management_point("climateControlMainZone")
    assert climate_point is not None
    room_unique_id = management_point_unique_id(
        gateway.id, climate_point.embedded_id, "roomTemperature"
    )
    offset_unique_id = management_point_unique_id(
        gateway.id, climate_point.embedded_id, LEAVING_WATER_OFFSET
    )
    deleted = entity_registry.async_get_or_create(
        Platform.CLIMATE,
        DOMAIN,
        room_unique_id,
        config_entry=config_entry,
        suggested_object_id="old_room",
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    entity_registry.async_remove(deleted.entity_id)
    entity_registry.async_get_or_create(
        Platform.CLIMATE,
        DOMAIN,
        offset_unique_id,
        config_entry=config_entry,
        suggested_object_id="altherma",
        disabled_by=None,
    )
    hass.config_entries.async_update_entry(config_entry, minor_version=5)

    await _async_setup_fixture(hass, config_entry, "altherma")

    zone = entity_registry.async_get("climate.altherma")
    assert zone is not None
    assert zone.unique_id == room_unique_id
    assert zone.disabled_by is None
    assert entity_registry.async_get(deleted.entity_id) is None


async def test_upgrade_keeps_zone_climate_of_other_account(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    issue_registry: ir.IssueRegistry,
) -> None:
    """Leave the zone's climate entity of another account sharing the gateway."""
    other_entry = MockConfigEntry(
        domain=DOMAIN, title="Other account", unique_id="account-2"
    )
    other_entry.add_to_hass(hass)
    gateway = _load_gateway_devices("altherma")[0]
    climate_point = gateway.management_point("climateControlMainZone")
    assert climate_point is not None
    room_unique_id = management_point_unique_id(
        gateway.id, climate_point.embedded_id, "roomTemperature"
    )
    offset_unique_id = management_point_unique_id(
        gateway.id, climate_point.embedded_id, LEAVING_WATER_OFFSET
    )
    other_zone = entity_registry.async_get_or_create(
        Platform.CLIMATE,
        DOMAIN,
        room_unique_id,
        config_entry=other_entry,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    used = entity_registry.async_get_or_create(
        Platform.CLIMATE,
        DOMAIN,
        offset_unique_id,
        config_entry=config_entry,
        suggested_object_id="altherma",
    )
    hass.config_entries.async_update_entry(config_entry, minor_version=5)

    await _async_setup_fixture(hass, config_entry, "altherma")

    kept = entity_registry.async_get(other_zone.entity_id)
    assert kept is not None
    assert kept.id == other_zone.id
    assert kept.config_entry_id == other_entry.entry_id
    assert kept.disabled_by is er.RegistryEntryDisabler.USER
    assert entity_registry.async_get(used.entity_id) is None
    issue = issue_registry.async_get_issue(
        DOMAIN, f"v5_removed_climate_{offset_unique_id}"
    )
    assert issue is not None
    assert issue.translation_key == "climate_target_removed"


async def test_upgrade_does_not_report_disabled_removed_entities(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    issue_registry: ir.IssueRegistry,
) -> None:
    """Leave the zone's climate entity alone when the removed one was unused."""
    gateway = _load_gateway_devices("altherma")[0]
    climate_point = gateway.management_point("climateControlMainZone")
    assert climate_point is not None
    room_unique_id = management_point_unique_id(
        gateway.id, climate_point.embedded_id, "roomTemperature"
    )
    offset_unique_id = management_point_unique_id(
        gateway.id, climate_point.embedded_id, LEAVING_WATER_OFFSET
    )
    zone = entity_registry.async_get_or_create(
        Platform.CLIMATE,
        DOMAIN,
        room_unique_id,
        config_entry=config_entry,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    unused = entity_registry.async_get_or_create(
        Platform.CLIMATE,
        DOMAIN,
        offset_unique_id,
        config_entry=config_entry,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    hass.config_entries.async_update_entry(config_entry, minor_version=5)

    await _async_setup_fixture(hass, config_entry, "altherma")

    assert entity_registry.async_get(unused.entity_id) is None
    kept = entity_registry.async_get(zone.entity_id)
    assert kept is not None
    assert kept.disabled_by is er.RegistryEntryDisabler.USER
    assert not [
        issue
        for (domain, _), issue in issue_registry.issues.items()
        if domain == DOMAIN
    ]


async def test_upgrade_from_6_0_removes_secondary_climate_entities(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Keep one climate entity per zone; its other target becomes a number."""
    gateway = _load_gateway_devices("altherma")[0]
    climate_point = gateway.management_point("climateControlMainZone")
    assert climate_point is not None
    room_unique_id = management_point_unique_id(
        gateway.id, climate_point.embedded_id, "roomTemperature"
    )
    leaving_water_unique_id = management_point_unique_id(
        gateway.id, climate_point.embedded_id, "leavingWaterTemperature"
    )
    retained = entity_registry.async_get_or_create(
        Platform.CLIMATE,
        DOMAIN,
        room_unique_id,
        config_entry=config_entry,
        suggested_object_id="preserved_room_temperature",
    )
    secondary = entity_registry.async_get_or_create(
        Platform.CLIMATE,
        DOMAIN,
        leaving_water_unique_id,
        config_entry=config_entry,
    )
    hass.config_entries.async_update_entry(config_entry, minor_version=5)

    await _async_setup_fixture(hass, config_entry, "altherma")

    assert config_entry.minor_version == CONFIG_ENTRY_MINOR_VERSION
    assert (
        entity_registry.async_get_entity_id(Platform.CLIMATE, DOMAIN, room_unique_id)
        == retained.entity_id
    )
    assert entity_registry.async_get(secondary.entity_id) is None
    assert entity_registry.async_get_entity_id(
        Platform.NUMBER, DOMAIN, leaving_water_unique_id
    )


async def test_upgrade_removes_climate_entities_of_disappeared_targets(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    issue_registry: ir.IssueRegistry,
) -> None:
    """Remove climate entities of targets the zone no longer advertises."""
    gateway = _load_gateway_devices("altherma3m")[0]
    climate_point = gateway.management_point("climateControlMainZone")
    assert climate_point is not None
    offset_unique_id = management_point_unique_id(
        gateway.id, climate_point.embedded_id, LEAVING_WATER_OFFSET
    )
    retained = entity_registry.async_get_or_create(
        Platform.CLIMATE, DOMAIN, offset_unique_id, config_entry=config_entry
    )
    disappeared = [
        entity_registry.async_get_or_create(
            Platform.CLIMATE,
            DOMAIN,
            management_point_unique_id(
                gateway.id, climate_point.embedded_id, setpoint_type
            ),
            config_entry=config_entry,
        )
        for setpoint_type in ("roomTemperature", "leavingWaterTemperature")
    ]
    hass.config_entries.async_update_entry(config_entry, minor_version=5)

    await _async_setup_fixture(hass, config_entry, "altherma3m")

    assert (
        entity_registry.async_get_entity_id(Platform.CLIMATE, DOMAIN, offset_unique_id)
        == retained.entity_id
    )
    for entry in disappeared:
        assert entity_registry.async_get(entry.entity_id) is None
        # Reported even though nothing uses it, and without a number
        issue = issue_registry.async_get_issue(
            DOMAIN, f"v5_removed_climate_{entry.unique_id}"
        )
        assert issue is not None
        assert issue.translation_key == "climate_entity_removed"


async def test_upgrade_removes_unsupported_climate_and_water_heater(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    issue_registry: ir.IssueRegistry,
) -> None:
    """Remove v5 entities for which v6 has no climate or water heater."""
    gateway = _load_gateway_devices("gas")[0]
    climate_point = gateway.management_points_by_type("climateControl")[0]
    tank_point = gateway.management_points_by_type("domesticHotWaterTank")[0]
    calculated_unique_id = management_point_unique_id(
        gateway.id, climate_point.embedded_id, "calculatedLeavingWaterTemperature"
    )
    calculated = entity_registry.async_get_or_create(
        Platform.CLIMATE, DOMAIN, calculated_unique_id, config_entry=config_entry
    )
    water_heater = entity_registry.async_get_or_create(
        Platform.WATER_HEATER,
        DOMAIN,
        management_point_unique_id(gateway.id, tank_point.embedded_id),
        config_entry=config_entry,
    )
    hass.config_entries.async_update_entry(config_entry, minor_version=3)

    await _async_setup_fixture(hass, config_entry, "gas")

    assert entity_registry.async_get(water_heater.entity_id) is None
    # The zone had no climate entity, so it takes over the calculated one's ID
    zone = entity_registry.async_get(calculated.entity_id)
    assert zone is not None
    assert zone.unique_id == management_point_unique_id(
        gateway.id, climate_point.embedded_id, "roomTemperature"
    )
    issue = issue_registry.async_get_issue(
        DOMAIN, f"v5_removed_climate_{calculated_unique_id}"
    )
    assert issue is not None
    assert issue.translation_key == "climate_entity_moved"


async def test_upgrade_reports_calculated_climate_of_zone_without_climate(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    issue_registry: ir.IssueRegistry,
) -> None:
    """Report a removed climate entity even when its zone keeps none."""
    fixture = json.loads((FIXTURE_PATH / "gas.json").read_text())
    for point in fixture[0]["managementPoints"]:
        if point["managementPointType"] == "climateControl":
            for mode in point["temperatureControl"]["value"]["operationModes"].values():
                for setpoint_type in ("roomTemperature", "leavingWaterTemperature"):
                    mode["setpoints"].pop(setpoint_type, None)
    gateway_devices = [GatewayDevice.from_dict(device) for device in fixture]
    climate_point = gateway_devices[0].management_points_by_type("climateControl")[0]
    assert climate_point.climate_control is not None
    assert list(climate_point.climate_control.setpoint_types) == [
        "calculatedLeavingWaterTemperature"
    ]
    removed = entity_registry.async_get_or_create(
        Platform.CLIMATE,
        DOMAIN,
        management_point_unique_id(
            gateway_devices[0].id,
            climate_point.embedded_id,
            "calculatedLeavingWaterTemperature",
        ),
        config_entry=config_entry,
    )
    hass.config_entries.async_update_entry(config_entry, minor_version=3)

    await _async_setup_fixture(
        hass, config_entry, "gas", gateway_devices=gateway_devices
    )

    assert entity_registry.async_get(removed.entity_id) is None
    issue = issue_registry.async_get_issue(
        DOMAIN, f"v5_removed_climate_{removed.unique_id}"
    )
    assert issue is not None
    assert issue.translation_key == "climate_calculated_removed"


async def test_upgrade_reports_calculated_climate_as_sensor(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    issue_registry: ir.IssueRegistry,
) -> None:
    """Point to the sensor when the zone keeps its own climate entity."""
    gateway = _load_gateway_devices("gas")[0]
    climate_point = gateway.management_points_by_type("climateControl")[0]
    entity_registry.async_get_or_create(
        Platform.CLIMATE,
        DOMAIN,
        management_point_unique_id(
            gateway.id, climate_point.embedded_id, "roomTemperature"
        ),
        config_entry=config_entry,
    )
    calculated = entity_registry.async_get_or_create(
        Platform.CLIMATE,
        DOMAIN,
        management_point_unique_id(
            gateway.id, climate_point.embedded_id, "calculatedLeavingWaterTemperature"
        ),
        config_entry=config_entry,
    )
    hass.config_entries.async_update_entry(config_entry, minor_version=3)

    await _async_setup_fixture(hass, config_entry, "gas")

    assert entity_registry.async_get(calculated.entity_id) is None
    issue = issue_registry.async_get_issue(
        DOMAIN, f"v5_removed_climate_{calculated.unique_id}"
    )
    assert issue is not None
    assert issue.translation_key == "climate_calculated_removed"


async def test_upgrade_reports_removed_entity_used_by_script(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    issue_registry: ir.IssueRegistry,
) -> None:
    """Report another removed entity only where a script still uses it."""
    gateway = _load_gateway_devices("gas")[0]
    tank_point = gateway.management_points_by_type("domesticHotWaterTank")[0]
    tank_unique_id = management_point_unique_id(gateway.id, tank_point.embedded_id)
    removed = entity_registry.async_get_or_create(
        Platform.WATER_HEATER, DOMAIN, tank_unique_id, config_entry=config_entry
    )
    assert await async_setup_component(
        hass,
        "script",
        {
            "script": {
                "hot_water_off": {
                    "alias": "Hot water off",
                    "sequence": {
                        "action": "water_heater.turn_off",
                        "target": {"entity_id": removed.entity_id},
                    },
                },
                # Targets the entity by its registry ID
                "hot_water_on": {
                    "alias": "Hot water on",
                    "sequence": {
                        "action": "water_heater.turn_on",
                        "target": {"entity_id": removed.id},
                    },
                },
                "both": {
                    "alias": "Both",
                    "sequence": {
                        "action": "water_heater.turn_on",
                        "target": {"entity_id": [removed.entity_id, removed.id]},
                    },
                },
            }
        },
    )
    # Without an ID, an automation has no editor page to link to
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "alias": "Hot water [night]",
                "triggers": {"trigger": "event", "event_type": "test"},
                "actions": {
                    "action": "water_heater.turn_on",
                    "target": {"entity_id": removed.entity_id},
                },
            }
        },
    )
    hass.config_entries.async_update_entry(config_entry, minor_version=3)

    await _async_setup_fixture(hass, config_entry, "gas")

    assert entity_registry.async_get(removed.entity_id) is None
    issue = issue_registry.async_get_issue(
        DOMAIN, f"v5_removed_water_heater_{tank_unique_id}"
    )
    assert issue is not None
    assert issue.translation_key == "entity_removed_used"
    assert issue.translation_placeholders == {
        "entity_id": removed.entity_id,
        "items": (
            "- Hot water \\[night\\]\n"
            "- [Both](/config/script/edit/both)\n"
            "- [Hot water off](/config/script/edit/hot_water_off)\n"
            "- [Hot water on](/config/script/edit/hot_water_on)"
        ),
    }


async def test_upgrade_preserves_controllable_water_heater(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Keep a v5 water heater that v6 can still control."""
    gateway = _load_gateway_devices("altherma")[0]
    tank_point = gateway.management_points_by_type("domesticHotWaterTank")[0]
    retained = entity_registry.async_get_or_create(
        Platform.WATER_HEATER,
        DOMAIN,
        management_point_unique_id(gateway.id, tank_point.embedded_id),
        config_entry=config_entry,
        suggested_object_id="preserved_tank",
    )
    hass.config_entries.async_update_entry(config_entry, minor_version=3)

    await _async_setup_fixture(hass, config_entry, "altherma")

    assert entity_registry.async_get(retained.entity_id) is not None
    assert hass.states.get(retained.entity_id) is not None


@pytest.mark.parametrize(
    ("gateway_area", "expected_area"),
    [(None, "climateControl"), ("existing", "existing")],
)
async def test_upgrade_merges_empty_child_devices_into_gateway(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    area_registry: ar.AreaRegistry,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
    label_registry: lr.LabelRegistry,
    gateway_area: str | None,
    expected_area: str,
) -> None:
    """Remove v5 gateway and single-zone devices without losing user data."""
    gateway = _load_gateway_devices("minimal_data")[0]
    gateway_entry = device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={(DOMAIN, gateway.id)},
    )
    device_registry.async_update_device(
        gateway_entry.id,
        area_id=(
            area_registry.async_get_or_create(gateway_area).id if gateway_area else None
        ),
        labels={label_registry.async_create("existing").label_id},
    )
    points = [
        *gateway.management_points_by_type("gateway"),
        *gateway.management_points_by_type("climateControl"),
    ]
    assert len(points) == 2
    legacy = []
    for point in points:
        child = device_registry.async_get_or_create(
            config_entry_id=config_entry.entry_id,
            identifiers={(DOMAIN, f"{gateway.id}{point.management_point_type}")},
            via_device_id=gateway_entry.id,
        )
        device_registry.async_update_device(
            child.id,
            area_id=area_registry.async_get_or_create(point.management_point_type).id,
            labels={label_registry.async_create(point.management_point_type).label_id},
        )
        # A disabled entity is never re-added by a platform.
        entity = entity_registry.async_get_or_create(
            Platform.SENSOR,
            DOMAIN,
            management_point_unique_id(gateway.id, point.embedded_id, "custom"),
            config_entry=config_entry,
            device_id=child.id,
            disabled_by=er.RegistryEntryDisabler.USER,
        )
        legacy.append((child, entity))
    hass.config_entries.async_update_entry(config_entry, minor_version=3)

    await _async_setup_fixture(hass, config_entry, "minimal_data")

    for child, entity in legacy:
        assert device_registry.async_get(child.id) is None
        migrated = entity_registry.async_get(entity.entity_id)
        assert migrated is not None
        assert migrated.device_id == gateway_entry.id
        assert migrated.disabled_by is er.RegistryEntryDisabler.USER

    migrated_gateway = device_registry.async_get(gateway_entry.id)
    assert migrated_gateway is not None
    expected = area_registry.async_get_area_by_name(expected_area)
    assert expected is not None
    assert migrated_gateway.area_id == expected.id
    assert migrated_gateway.labels == {
        "existing",
        "gateway",
        "climatecontrol",
    }


@pytest.mark.parametrize("gateways_first", [[], None])
async def test_upgrade_keeps_entities_of_disabled_device_disabled(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
    mock_onecta_client: MockOnectaClient,
    gateways_first: list[GatewayDevice] | None,
) -> None:
    """Keep entities disabled when their disabled v5 device is merged."""
    gateway = _load_gateway_devices("minimal_data")[0]
    point = gateway.management_points_by_type("climateControl")[0]
    gateway_entry = device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={(DOMAIN, gateway.id)},
    )
    child = device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={(DOMAIN, f"{gateway.id}climateControl")},
        via_device_id=gateway_entry.id,
    )
    entity = entity_registry.async_get_or_create(
        Platform.SENSOR,
        DOMAIN,
        management_point_unique_id(gateway.id, point.embedded_id, "custom"),
        config_entry=config_entry,
        device_id=child.id,
    )
    device_registry.async_update_device(
        child.id, disabled_by=dr.DeviceEntryDisabler.USER
    )
    await hass.async_block_till_done()
    disabled = entity_registry.async_get(entity.entity_id)
    assert disabled is not None
    assert disabled.disabled_by is er.RegistryEntryDisabler.DEVICE
    hass.config_entries.async_update_entry(config_entry, minor_version=3)

    await _async_setup_fixture(
        hass, config_entry, "minimal_data", gateway_devices=gateways_first
    )
    mock_onecta_client.get_gateway_devices.return_value = [gateway]
    await config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert device_registry.async_get(child.id) is None
    migrated = entity_registry.async_get(entity.entity_id)
    assert migrated is not None
    assert migrated.device_id == gateway_entry.id
    assert migrated.disabled_by is er.RegistryEntryDisabler.USER


async def test_upgrade_waits_for_other_points_of_v5_gateway(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Keep the cleanup pending while only the gateway point is reported."""
    gateway = _load_gateway_devices("minimal_data")[0]
    gateway_entry = device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={(DOMAIN, gateway.id)},
    )
    for point in gateway.management_points:
        device_registry.async_get_or_create(
            config_entry_id=config_entry.entry_id,
            identifiers={(DOMAIN, f"{gateway.id}{point.management_point_type}")},
            via_device_id=gateway_entry.id,
        )
    hass.config_entries.async_update_entry(config_entry, minor_version=3)
    partial_gateway = deepcopy(gateway)
    partial_gateway.management_points = gateway.management_points_by_type("gateway")

    await _async_setup_fixture(
        hass, config_entry, "minimal_data", gateway_devices=[partial_gateway]
    )
    assert config_entry.data["pending_v5_cleanup_gateway_ids"] == [gateway.id]

    mock_onecta_client.get_gateway_devices.return_value = [gateway]
    await config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert "pending_v5_cleanup_gateway_ids" not in config_entry.data
    identifiers = {
        identifier
        for device_entry in dr.async_entries_for_config_entry(
            device_registry, config_entry.entry_id
        )
        for _, identifier in device_entry.identifiers
        if identifier.startswith(gateway.id)
    }
    assert identifiers == {
        gateway.id,
        *(
            management_point_unique_id(gateway.id, point.embedded_id)
            for point in gateway.management_points
            if point.management_point_type not in {"gateway", "climateControl"}
        ),
    }


async def test_upgrade_completes_for_gateway_without_other_points(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Clean up a HomeHub, which only has a gateway point."""
    gateway = _load_gateway_devices("homehub")[0]
    gateway_entry = device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={(DOMAIN, gateway.id)},
    )
    child = device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={(DOMAIN, f"{gateway.id}gateway")},
        via_device_id=gateway_entry.id,
    )
    hass.config_entries.async_update_entry(config_entry, minor_version=3)

    await _async_setup_fixture(hass, config_entry, "homehub")

    assert "pending_v5_cleanup_gateway_ids" not in config_entry.data
    assert device_registry.async_get(child.id) is None


async def test_upgrade_preserves_multiple_climate_zone_devices(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Keep the v5 zone devices of a gateway with several climate zones."""
    gateway = _load_gateway_devices("minimal_data")[0]
    zone = gateway.management_points_by_type("climateControl")[0]
    second_zone = deepcopy(zone)
    second_zone.embedded_id = "second_zone"
    gateway.management_points.append(second_zone)
    gateway_entry = device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={(DOMAIN, gateway.id)},
    )
    identifiers = {
        (DOMAIN, management_point_unique_id(gateway.id, point.embedded_id))
        for point in (zone, second_zone)
    }
    zone_devices = [
        device_registry.async_get_or_create(
            config_entry_id=config_entry.entry_id,
            identifiers={identifier},
            via_device_id=gateway_entry.id,
        )
        for identifier in identifiers
    ]
    remove_obsolete_v5_devices(
        hass, config_entry, {gateway.id: DaikinOnectaDevice(gateway)}
    )

    for zone_device in zone_devices:
        assert device_registry.async_get(zone_device.id) is not None


async def test_upgrade_removes_scalar_entity_from_old_platform(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Remove a v5 scalar entity when v6 assigns its key to another platform."""
    gateways = _load_gateway_devices("altherma")
    gateway = gateways[1]
    point = gateway.management_point("indoorUnit")
    assert point is not None
    unique_id = management_point_unique_id(
        gateway.id, point.embedded_id, "dryKeepSetting"
    )
    obsolete = entity_registry.async_get_or_create(
        Platform.SENSOR,
        DOMAIN,
        unique_id,
        config_entry=config_entry,
    )
    hass.config_entries.async_update_entry(config_entry, minor_version=3)

    await _async_setup_fixture(hass, config_entry, "altherma")

    assert entity_registry.async_get(obsolete.entity_id) is None
    assert entity_registry.async_get_entity_id(
        Platform.BINARY_SENSOR, DOMAIN, unique_id
    )


async def test_destructive_migration_cleanup_runs_only_once(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Do not remove registry entries from later partial gateway responses."""
    await _async_setup_fixture(hass, config_entry, "minimal_data")
    assert config_entry.minor_version == CONFIG_ENTRY_MINOR_VERSION
    gateway = _load_gateway_devices("minimal_data")[0]
    point = gateway.management_points_by_type("climateControl")[0]
    stale = entity_registry.async_get_or_create(
        Platform.SENSOR,
        DOMAIN,
        management_point_unique_id(gateway.id, point.embedded_id, "onOffMode"),
        config_entry=config_entry,
    )
    mock_onecta_client.get_gateway_devices.return_value = [gateway]

    await config_entry.runtime_data.async_refresh()

    assert entity_registry.async_get(stale.entity_id) is not None


async def test_destructive_cleanup_waits_for_offline_gateway(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Clean obsolete v5 entities once an offline gateway returns."""
    gateway = _load_gateway_devices("minimal_data")[0]
    point = gateway.management_points_by_type("climateControl")[0]
    unique_id = management_point_unique_id(gateway.id, point.embedded_id, "controlMode")
    device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={(DOMAIN, gateway.id)},
    )
    obsolete = entity_registry.async_get_or_create(
        Platform.SWITCH,
        DOMAIN,
        unique_id,
        config_entry=config_entry,
    )

    await _async_setup_fixture(hass, config_entry, "minimal_data", gateway_devices=[])

    assert config_entry.minor_version == CONFIG_ENTRY_MINOR_VERSION
    assert config_entry.data["pending_v5_cleanup_gateway_ids"] == [gateway.id]
    assert entity_registry.async_get(obsolete.entity_id) is not None
    assert not hass.states.async_entity_ids(Platform.CLIMATE)

    mock_onecta_client.get_gateway_devices.return_value = [gateway]
    await config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert "pending_v5_cleanup_gateway_ids" not in config_entry.data
    assert entity_registry.async_get(obsolete.entity_id) is None
    # The gateway's entities appear in the same poll.
    assert hass.states.async_entity_ids(Platform.CLIMATE)


async def test_handover_waits_for_offline_gateway(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
    issue_registry: ir.IssueRegistry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Hand over the used climate entity once an offline gateway returns."""
    gateway = _load_gateway_devices("altherma")[0]
    climate_point = gateway.management_point("climateControlMainZone")
    assert climate_point is not None
    room_unique_id = management_point_unique_id(
        gateway.id, climate_point.embedded_id, "roomTemperature"
    )
    offset_unique_id = management_point_unique_id(
        gateway.id, climate_point.embedded_id, LEAVING_WATER_OFFSET
    )
    device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={(DOMAIN, gateway.id)},
    )
    # The user deleted the zone's climate entity in v5 and used the offset one
    used = entity_registry.async_get_or_create(
        Platform.CLIMATE,
        DOMAIN,
        offset_unique_id,
        config_entry=config_entry,
        suggested_object_id="altherma",
    )
    offline_gateway = deepcopy(gateway)
    assert offline_gateway.cloud_connection is not None
    offline_gateway.cloud_connection.value = False

    await _async_setup_fixture(
        hass, config_entry, "altherma", gateway_devices=[offline_gateway]
    )

    assert config_entry.data["pending_v5_cleanup_gateway_ids"] == [gateway.id]
    assert (
        entity_registry.async_get_entity_id(Platform.CLIMATE, DOMAIN, room_unique_id)
        is None
    )

    mock_onecta_client.get_gateway_devices.return_value = [gateway]
    await config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert "pending_v5_cleanup_gateway_ids" not in config_entry.data
    zone = entity_registry.async_get(used.entity_id)
    assert zone is not None
    assert zone.id == used.id
    assert zone.unique_id == room_unique_id
    # The zone's climate entity appears in the same poll
    assert hass.states.get(used.entity_id) is not None
    issue = issue_registry.async_get_issue(
        DOMAIN, f"v5_removed_climate_{offset_unique_id}"
    )
    assert issue is not None
    assert issue.translation_key == "climate_target_moved"


async def _assert_destructive_cleanup_waits_for_gateway(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
    mock_onecta_client: MockOnectaClient,
    gateway_response: GatewayDevice,
) -> None:
    """Assert cleanup waits until a complete online gateway response."""
    gateway = _load_gateway_devices("minimal_data")[0]
    point = gateway.management_points_by_type("climateControl")[0]
    unique_id = management_point_unique_id(gateway.id, point.embedded_id, "controlMode")
    device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={(DOMAIN, gateway.id)},
    )
    obsolete = entity_registry.async_get_or_create(
        Platform.SWITCH,
        DOMAIN,
        unique_id,
        config_entry=config_entry,
    )
    await _async_setup_fixture(
        hass, config_entry, "minimal_data", gateway_devices=[gateway_response]
    )

    assert config_entry.minor_version == CONFIG_ENTRY_MINOR_VERSION
    assert config_entry.data["pending_v5_cleanup_gateway_ids"] == [gateway.id]
    assert entity_registry.async_get(obsolete.entity_id) is not None

    mock_onecta_client.get_gateway_devices.return_value = [gateway]
    await config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert "pending_v5_cleanup_gateway_ids" not in config_entry.data
    assert entity_registry.async_get(obsolete.entity_id) is None


async def test_destructive_cleanup_waits_for_returned_offline_gateway(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Keep v5 entities when the response contains an offline gateway."""
    offline_gateway = _load_gateway_devices("minimal_data")[0]
    offline_gateway.cloud_connection.value = False

    await _assert_destructive_cleanup_waits_for_gateway(
        hass,
        config_entry,
        device_registry,
        entity_registry,
        mock_onecta_client,
        offline_gateway,
    )


async def test_destructive_cleanup_waits_for_complete_gateway(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Keep v5 entities when a gateway response omits management points."""
    partial_gateway = _load_gateway_devices("minimal_data")[0]
    partial_gateway.management_points = []

    await _assert_destructive_cleanup_waits_for_gateway(
        hass,
        config_entry,
        device_registry,
        entity_registry,
        mock_onecta_client,
        partial_gateway,
    )


async def test_registry_migration_waits_for_complete_gateway(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Migrate legacy child devices after management points become available."""
    gateway = _load_gateway_devices("minimal_data")[0]
    point = gateway.management_points_by_type("indoorUnitHydro")[0]
    gateway_entry = device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={(DOMAIN, gateway.id)},
    )
    legacy_identifier = (DOMAIN, f"{gateway.id}{point.management_point_type}")
    legacy_child = device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={legacy_identifier},
        via_device_id=gateway_entry.id,
    )
    partial_gateway = deepcopy(gateway)
    partial_gateway.management_points = []

    await _async_setup_fixture(
        hass, config_entry, "minimal_data", gateway_devices=[partial_gateway]
    )

    unchanged_child = device_registry.async_get(legacy_child.id)
    assert unchanged_child is not None
    assert unchanged_child.identifiers == {legacy_identifier}
    assert config_entry.data["pending_v5_cleanup_gateway_ids"] == [gateway.id]

    mock_onecta_client.get_gateway_devices.return_value = [gateway]
    await config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    migrated_child = device_registry.async_get(legacy_child.id)
    assert migrated_child is not None
    assert migrated_child.identifiers == {
        (DOMAIN, management_point_unique_id(gateway.id, point.embedded_id))
    }
    assert "pending_v5_cleanup_gateway_ids" not in config_entry.data


async def test_upgrade_preserves_supported_firmware_update_entity(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Keep a v5 firmware entity when v6 can install an offered update."""
    gateway = _load_gateway_devices("altherma_firmwareupdate")[0]
    point = gateway.management_point("gateway")
    assert point is not None
    unique_id = management_point_unique_id(gateway.id, point.embedded_id, "firmware")
    retained = entity_registry.async_get_or_create(
        Platform.UPDATE,
        DOMAIN,
        unique_id,
        config_entry=config_entry,
        suggested_object_id="preserved_firmware_update",
    )
    hass.config_entries.async_update_entry(config_entry, minor_version=3)

    await _async_setup_fixture(hass, config_entry, "altherma_firmwareupdate")

    assert (
        entity_registry.async_get_entity_id(Platform.UPDATE, DOMAIN, unique_id)
        == retained.entity_id
    )


async def test_migrate_all_legacy_entity_unique_id_forms(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Preserve every unique-ID migration supported by the v5 integration."""
    gateway = _load_gateway_devices("dry")[0]
    first_zone = gateway.management_points_by_type("climateControl")[0]
    second_zone = deepcopy(first_zone)
    second_zone.embedded_id = "second-zone"
    gateway.management_points.append(second_zone)
    gateway_point = gateway.gateway_management_point
    assert gateway_point is not None
    legacy_to_expected = {
        (
            Platform.SENSOR,
            f"{gateway.id}_climateControl_None_errorCode",
        ): management_point_unique_id(gateway.id, first_zone.embedded_id, "errorCode"),
        (
            Platform.SENSOR,
            f"{gateway.id}_climateControl_sensoryData_roomTemperature",
        ): management_point_unique_id(
            gateway.id, first_zone.embedded_id, "sensory_data", "roomTemperature"
        ),
        (
            Platform.BINARY_SENSOR,
            f"{gateway.id}_{first_zone.embedded_id}_None_isInErrorState",
        ): management_point_unique_id(
            gateway.id, first_zone.embedded_id, "isInErrorState"
        ),
        (
            Platform.CLIMATE,
            f"{gateway.id}_roomTemperature",
        ): management_point_unique_id(
            gateway.id, second_zone.embedded_id, "roomTemperature"
        ),
        (
            Platform.UPDATE,
            f"{gateway.id}_{gateway_point.embedded_id}_firmware_update",
        ): management_point_unique_id(
            gateway.id, gateway_point.embedded_id, "firmware"
        ),
        (
            Platform.SENSOR,
            f"{gateway.id}_climateControl_electrical_heating_d",
        ): management_point_unique_id(
            gateway.id,
            first_zone.embedded_id,
            "electrical",
            "heating",
            "daily",
            "consumption",
        ),
        (
            Platform.SENSOR,
            f"{gateway.id}_{second_zone.embedded_id}_thermal_cooling_m_output",
        ): management_point_unique_id(
            gateway.id,
            second_zone.embedded_id,
            "thermal",
            "cooling",
            "yearly",
            "output",
        ),
    }
    entries = {
        old_unique_id: entity_registry.async_get_or_create(
            platform,
            DOMAIN,
            old_unique_id,
            config_entry=config_entry,
        )
        for (platform, old_unique_id), _new_unique_id in legacy_to_expected.items()
    }
    absent_zone_unique_id = management_point_unique_id(
        gateway.id, "temporarily-missing-zone", "roomTemperature"
    )
    absent_zone = entity_registry.async_get_or_create(
        Platform.CLIMATE,
        DOMAIN,
        absent_zone_unique_id,
        config_entry=config_entry,
    )

    migrate_legacy_registry_entries(
        hass,
        config_entry,
        {gateway.id: DaikinOnectaDevice(gateway)},
    )

    for (_platform, old_unique_id), expected_unique_id in legacy_to_expected.items():
        migrated = entity_registry.async_get(entries[old_unique_id].entity_id)
        assert migrated is not None
        assert migrated.unique_id == expected_unique_id
    assert entity_registry.async_get(absent_zone.entity_id).unique_id == (
        absent_zone_unique_id
    )


async def test_gateway_returning_after_setup_is_migrated_before_discovery(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Migrate a gateway first seen after the entry has already loaded."""
    gateway = _load_gateway_devices("minimal_data")[0]
    point = gateway.management_points_by_type("climateControl")[0]
    legacy_device = device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={(DOMAIN, f"{gateway.id}{point.embedded_id}")},
    )
    legacy_entity = entity_registry.async_get_or_create(
        Platform.CLIMATE,
        DOMAIN,
        f"{gateway.id}_roomTemperature",
        config_entry=config_entry,
    )
    mock_onecta_client.get_gateway_devices.return_value = []
    with patch(
        "homeassistant.helpers.config_entry_oauth2_flow."
        "async_get_config_entry_implementation",
        return_value=MagicMock(),
    ):
        assert await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()

    mock_onecta_client.get_gateway_devices.return_value = [gateway]
    await config_entry.runtime_data.async_refresh()

    assert config_entry.minor_version == CONFIG_ENTRY_MINOR_VERSION
    migrated_device = device_registry.async_get(legacy_device.id)
    assert migrated_device is not None
    assert migrated_device.identifiers == {
        (DOMAIN, management_point_unique_id(gateway.id, point.embedded_id))
    }
    migrated_entity = entity_registry.async_get(legacy_entity.entity_id)
    assert migrated_entity is not None
    assert migrated_entity.unique_id == management_point_unique_id(
        gateway.id, point.embedded_id, "roomTemperature"
    )
