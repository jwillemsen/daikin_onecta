"""Registry migrations from earlier Daikin Onecta custom releases."""

from collections import defaultdict

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import DOMAIN, ENTITY_METADATA
from .device import DaikinOnectaDevice
from .utils import management_point_unique_id


def migrate_account_entity_unique_ids(
    hass: HomeAssistant, config_entry: ConfigEntry, account_id: str
) -> None:
    """Move gateway-specific account entities to shared account IDs."""
    registry = er.async_get(hass)
    entries = er.async_entries_for_config_entry(registry, config_entry.entry_id)

    for domain, suffix, legacy_suffixes in (
        ("button", "_refresh", ("_refresh",)),
        (
            "sensor",
            "_rate_limit_remaining_day",
            ("_rate_limit_remaining_day", "_limitsensor_remaining_day"),
        ),
    ):
        target_unique_id = f"{account_id}{suffix}"
        target_entity_id = registry.async_get_entity_id(
            domain, DOMAIN, target_unique_id
        )
        legacy_entries = sorted(
            (
                entry
                for entry in entries
                if entry.domain == domain
                and entry.platform == DOMAIN
                and entry.unique_id.endswith(legacy_suffixes)
                and entry.unique_id != target_unique_id
            ),
            key=lambda entry: (entry.entity_id, entry.unique_id),
        )
        if target_entity_id is None and legacy_entries:
            registry.async_update_entity(
                legacy_entries.pop(0).entity_id,
                new_unique_id=target_unique_id,
            )
        for entry in legacy_entries:
            registry.async_remove(entry.entity_id)


def migrate_legacy_registry_entries(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    devices: dict[str, DaikinOnectaDevice],
) -> None:
    """Migrate v5 management-point identifiers without replacing entries."""
    _migrate_device_identifiers(hass, config_entry, devices)
    _migrate_entity_unique_ids(hass, config_entry, devices)


def _migrate_device_identifiers(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    devices: dict[str, DaikinOnectaDevice],
) -> None:
    """Replace type-based and concatenated child-device identifiers."""
    registry = dr.async_get(hass)
    for device in devices.values():
        points_by_type: dict[str, list[str]] = defaultdict(list)
        for point in device.device.management_points:
            points_by_type[point.management_point_type].append(point.embedded_id)
            target_identifier = (
                DOMAIN,
                management_point_unique_id(device.id, point.embedded_id),
            )
            target = registry.async_get_device_by_identifier(
                target_identifier, config_entry.entry_id
            )
            for old_identifier in (
                (DOMAIN, f"{device.id}{point.embedded_id}"),
                (DOMAIN, f"{device.id}_{point.embedded_id}"),
            ):
                legacy = registry.async_get_device_by_identifier(
                    old_identifier, config_entry.entry_id
                )
                if legacy is None or old_identifier == target_identifier:
                    continue
                if target is not None and target.id != legacy.id:
                    continue
                identifiers = set(legacy.identifiers)
                identifiers.discard(old_identifier)
                identifiers.add(target_identifier)
                registry.async_update_device(
                    legacy.id,
                    new_identifiers=identifiers,
                )
                target = legacy

        for point_type, embedded_ids in points_by_type.items():
            legacy_identifier = (DOMAIN, f"{device.id}{point_type}")
            legacy = registry.async_get_device_by_identifier(
                legacy_identifier, config_entry.entry_id
            )
            if legacy is None:
                continue
            target_identifier = (
                DOMAIN,
                management_point_unique_id(device.id, embedded_ids[0]),
            )
            target = registry.async_get_device_by_identifier(
                target_identifier, config_entry.entry_id
            )
            if target is not None and target.id != legacy.id:
                continue
            identifiers = set(legacy.identifiers)
            identifiers.discard(legacy_identifier)
            identifiers.add(target_identifier)
            registry.async_update_device(legacy.id, new_identifiers=identifiers)


def _migrate_entity_unique_ids(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    devices: dict[str, DaikinOnectaDevice],
) -> None:
    """Migrate type-based v4 entity IDs to embedded management-point IDs."""
    registry = er.async_get(hass)
    entries = er.async_entries_for_config_entry(registry, config_entry.entry_id)
    metadata_keys = {metadata.key for metadata in ENTITY_METADATA}

    migrations: dict[tuple[str, str], str] = {}
    for device in devices.values():
        points_by_type: dict[str, list[str]] = defaultdict(list)
        for point in device.device.management_points:
            points_by_type[point.management_point_type].append(point.embedded_id)
            for key in metadata_keys:
                for prefix in (
                    f"{device.id}_{point.management_point_type}_None_",
                    f"{device.id}_{point.embedded_id}_None_",
                ):
                    migrations[("sensor", f"{prefix}{key}")] = (
                        management_point_unique_id(device.id, point.embedded_id, key)
                    )
                migrations[
                    (
                        "sensor",
                        f"{device.id}_{point.management_point_type}_sensoryData_{key}",
                    )
                ] = management_point_unique_id(
                    device.id, point.embedded_id, "sensory_data", key
                )
                migrations[
                    (
                        "sensor",
                        f"{device.id}_{point.embedded_id}_sensoryData_{key}",
                    )
                ] = management_point_unique_id(
                    device.id, point.embedded_id, "sensory_data", key
                )

        for domain in ("binary_sensor", "select", "switch", "update"):
            for entry in entries:
                if entry.domain != domain:
                    continue
                for point_type, embedded_ids in points_by_type.items():
                    old_prefix = f"{device.id}_{point_type}_"
                    if entry.unique_id.startswith(old_prefix):
                        migrations[(domain, entry.unique_id)] = (
                            management_point_unique_id(
                                device.id,
                                embedded_ids[0],
                                entry.unique_id.removeprefix(old_prefix),
                            )
                        )

        climate_points = points_by_type.get("climateControl", [])
        for entry in entries:
            if entry.domain == "climate" and climate_points:
                old_prefix = f"{device.id}_"
                if entry.unique_id.startswith(old_prefix) and not any(
                    entry.unique_id.startswith(f"{device.id}_{embedded_id}_")
                    for embedded_id in climate_points
                ):
                    migrations[("climate", entry.unique_id)] = (
                        management_point_unique_id(
                            device.id,
                            climate_points[0],
                            entry.unique_id.removeprefix(old_prefix),
                        )
                    )
            elif entry.domain == "water_heater" and entry.unique_id == device.id:
                for point_type in (
                    "domesticHotWaterTank",
                    "domesticHotWaterFlowThrough",
                ):
                    if hot_water_embedded_ids := points_by_type.get(point_type):
                        migrations[("water_heater", entry.unique_id)] = (
                            management_point_unique_id(
                                device.id, hot_water_embedded_ids[0]
                            )
                        )
                        break

    for entry in entries:
        if entry.platform != DOMAIN:
            continue
        new_unique_id = migrations.get((entry.domain, entry.unique_id))
        if new_unique_id is None:
            continue
        if registry.async_get_entity_id(entry.domain, DOMAIN, new_unique_id) is None:
            registry.async_update_entity(
                entry.entity_id,
                new_unique_id=new_unique_id,
            )
