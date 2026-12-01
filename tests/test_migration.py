"""Test migrations from earlier Daikin Onecta custom releases."""

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.daikin_onecta import async_migrate_entry
from custom_components.daikin_onecta.const import DOMAIN
from custom_components.daikin_onecta.device import DaikinOnectaDevice
from custom_components.daikin_onecta.migration import migrate_legacy_registry_entries
from custom_components.daikin_onecta.utils import management_point_unique_id

from .conftest import FAKE_ACCESS_TOKEN
from .platform_helpers import _load_gateway_devices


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
