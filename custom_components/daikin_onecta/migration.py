"""Registry migrations from earlier Daikin Onecta custom releases."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
import re

from homeassistant.components.automation import automations_with_entity
from homeassistant.components.script import scripts_with_entity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.device_registry import (
    CONNECTION_NETWORK_MAC,
    ChildDeviceEntry,
    DeviceEntryType,
)

from daikin_onecta.models import GatewayDevice

from .const import (
    CLIMATE_SETPOINT_PRIORITY,
    CLIMATE_SETPOINT_TYPES,
    DOMAIN,
    ENERGY_AGGREGATE_PERIODS,
    ENTITY_METADATA,
    PENDING_V5_CLEANUP_GATEWAY_IDS,
)
from .device import DaikinOnectaDevice
from .discovery import (
    has_firmware_update_entity,
    has_setpoint_number,
    has_water_heater_control,
    primary_climate_setpoint,
    scalar_platform_for_point,
)
from .utils import management_point_unique_id

UPGRADE_NOTES_URL = (
    "https://github.com/jwillemsen/daikin_onecta#upgrading-from-version-5"
)


def legacy_gateway_ids_for_cleanup(
    hass: HomeAssistant, config_entry: ConfigEntry
) -> set[str]:
    """Return gateway IDs whose v5 registry entries still need cleanup."""
    gateway_ids: set[str] = set()
    for device_entry in dr.async_entries_for_config_entry(
        dr.async_get(hass), config_entry.entry_id
    ):
        parent_device_id = (
            device_entry.parent_device_id
            if isinstance(device_entry, ChildDeviceEntry)
            else device_entry.via_device_id
        )
        if (
            parent_device_id is not None
            or device_entry.entry_type is DeviceEntryType.SERVICE
        ):
            continue
        gateway_ids.update(
            identifier
            for domain, identifier in device_entry.identifiers
            if domain == DOMAIN
        )
    return gateway_ids


def find_replaced_gateways(
    hass: HomeAssistant, config_entry: ConfigEntry, gateways: Iterable[GatewayDevice]
) -> dict[str, str]:
    """Return old to new IDs of gateways that Daikin gave a new ID.

    The MAC address identifies the hardware. Only an unregistered gateway that has
    the MAC address of a single registered gateway missing from the account counts.
    """
    registry = dr.async_get(hass)
    gateways = list(gateways)
    cloud_ids = {gateway.id for gateway in gateways}
    replaced: dict[str, str] = {}
    for gateway in gateways:
        if not gateway.mac_address or registry.async_get_device_by_identifier(
            (DOMAIN, gateway.id), config_entry.entry_id
        ):
            continue
        owner = registry.async_get_device_by_connection(
            (CONNECTION_NETWORK_MAC, dr.format_mac(gateway.mac_address)),
            config_entry.entry_id,
        )
        if owner is None:
            continue
        old_ids = [
            identifier for domain, identifier in owner.identifiers if domain == DOMAIN
        ]
        if len(old_ids) == 1 and old_ids[0] not in cloud_ids:
            replaced.setdefault(old_ids[0], gateway.id)
    return replaced


def migrate_replaced_gateways(
    hass: HomeAssistant, config_entry: ConfigEntry, replaced: dict[str, str]
) -> None:
    """Move the devices and entities of replaced gateways to their new IDs.

    The entities must not be loaded, because they keep their old unique ID.
    """
    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)
    for old_id, new_id in replaced.items():
        for device_entry in dr.async_entries_for_config_entry(
            device_registry, config_entry.entry_id
        ):
            identifiers = {
                (domain, new_id + identifier.removeprefix(old_id))
                if domain == DOMAIN and identifier.startswith(old_id)
                else (domain, identifier)
                for domain, identifier in device_entry.identifiers
            }
            if identifiers == device_entry.identifiers:
                continue
            if isinstance(device_entry, ChildDeviceEntry):
                device_registry.async_update_child_device(
                    device_entry.id, new_identifiers=identifiers
                )
            else:
                device_registry.async_update_device(
                    device_entry.id, new_identifiers=identifiers
                )
        for entity_entry in er.async_entries_for_config_entry(
            entity_registry, config_entry.entry_id
        ):
            if not entity_entry.unique_id.startswith(old_id):
                continue
            unique_id = new_id + entity_entry.unique_id.removeprefix(old_id)
            if (
                entity_registry.async_get_entity_id(
                    entity_entry.domain, entity_entry.platform, unique_id
                )
                is None
            ):
                entity_registry.async_update_entity(
                    entity_entry.entity_id, new_unique_id=unique_id
                )

    pending_ids = config_entry.data.get(PENDING_V5_CLEANUP_GATEWAY_IDS, ())
    if not replaced.keys().isdisjoint(pending_ids):
        hass.config_entries.async_update_entry(
            config_entry,
            data={
                **config_entry.data,
                PENDING_V5_CLEANUP_GATEWAY_IDS: sorted(
                    {replaced.get(gateway_id, gateway_id) for gateway_id in pending_ids}
                ),
            },
        )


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
            # Keep an entry the user enabled, as automations may refer to it.
            key=lambda entry: (
                entry.disabled_by is not None,
                entry.entity_id,
                entry.unique_id,
            ),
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


@dataclass(frozen=True, kw_only=True)
class _ClimateTarget:
    """A climate target of a zone that no longer has its own climate entity."""

    # None when the zone has no climate entity left
    zone_unique_id: str | None
    setpoint_type: str
    is_number: bool


def remove_obsolete_v5_entities(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    devices: dict[str, DaikinOnectaDevice],
) -> None:
    """Remove entries of earlier releases that are now exposed differently, once.

    A removed climate entity that was enabled gets a repair issue, so its user
    learns what replaced it and which automations and scripts use it. Other
    removed entities only get one when an automation or script uses them. When
    the zone's climate entity is missing or disabled, the climate entity the
    user had enabled becomes the zone's climate entity instead of being
    removed, so its HVAC mode and power keep working.
    """
    obsolete: dict[tuple[str, str], _ClimateTarget | None] = {}
    scalar_domains = {
        Platform.BINARY_SENSOR.value,
        Platform.SENSOR.value,
        Platform.SWITCH.value,
    }

    for device in devices.values():
        for point in device.device.management_points:
            if point.firmware is not None and not has_firmware_update_entity(point):
                obsolete[
                    (
                        Platform.UPDATE.value,
                        management_point_unique_id(
                            device.id, point.embedded_id, "firmware"
                        ),
                    )
                ] = None

            if not has_water_heater_control(point):
                obsolete[
                    (
                        Platform.WATER_HEATER.value,
                        management_point_unique_id(device.id, point.embedded_id),
                    )
                ] = None

            climate_control = point.climate_control
            if climate_control is not None:
                # A zone has one climate entity, for its primary target. v5
                # created one for every target type of the zone, including
                # calculated ones that v6 exposes as sensors. Also remove targets
                # that Daikin no longer advertises, for example after the
                # installer changed the control mode.
                primary = primary_climate_setpoint(climate_control)
                zone_unique_id = (
                    management_point_unique_id(device.id, point.embedded_id, primary)
                    if primary is not None
                    else None
                )
                calculated = {
                    setpoint_type
                    for setpoint_type in climate_control.setpoint_types
                    if setpoint_type not in CLIMATE_SETPOINT_TYPES
                }
                secondary = (
                    CLIMATE_SETPOINT_TYPES - {primary} if primary is not None else set()
                )
                for setpoint_type in calculated | secondary:
                    obsolete[
                        (
                            Platform.CLIMATE.value,
                            management_point_unique_id(
                                device.id, point.embedded_id, setpoint_type
                            ),
                        )
                    ] = _ClimateTarget(
                        zone_unique_id=zone_unique_id,
                        setpoint_type=setpoint_type,
                        is_number=has_setpoint_number(climate_control, setpoint_type),
                    )

            for name in point.scalar_characteristics():
                expected_platform = scalar_platform_for_point(point, name)
                expected_domain = (
                    expected_platform.value if expected_platform is not None else None
                )
                unique_id = management_point_unique_id(
                    device.id, point.embedded_id, name
                )
                obsolete.update(
                    ((domain, unique_id), None)
                    for domain in scalar_domains
                    if domain != expected_domain
                )

    registry = er.async_get(hass)
    removed = [
        entry
        for entry in er.async_entries_for_config_entry(registry, config_entry.entry_id)
        if entry.platform == DOMAIN and (entry.domain, entry.unique_id) in obsolete
    ]
    used = [entry for entry in removed if entry.disabled_by is None]
    taken_over = _hand_over_climate_entries(registry, used, obsolete)
    for entry in removed:
        if entry.entity_id not in taken_over:
            registry.async_remove(entry.entity_id)

    for entry in used:
        target = obsolete[(entry.domain, entry.unique_id)]
        if target is None:
            # Other removals only matter where something still refers to them
            translation_key = "entity_removed"
        elif entry.entity_id in taken_over:
            kind = "target" if target.is_number else "entity"
            translation_key = f"climate_{kind}_moved"
        elif target.setpoint_type not in CLIMATE_SETPOINT_TYPES:
            # A calculated target is now a sensor. A zone without a climate
            # entity only loses calculated targets.
            translation_key = "climate_calculated_removed"
        else:
            kind = "target" if target.is_number else "entity"
            translation_key = f"climate_{kind}_removed"
        _create_removed_entity_issue(
            hass,
            config_entry,
            entry,
            translation_key,
            # A removed climate entity is always reported
            only_when_used=target is None,
        )


def _hand_over_climate_entries(
    registry: er.EntityRegistry,
    used: list[er.RegistryEntry],
    obsolete: dict[tuple[str, str], _ClimateTarget | None],
) -> set[str]:
    """Make a used climate entry of a zone the zone's climate entity.

    Only when the zone's climate entity is missing or disabled, because the user
    then used the other one to control the zone. The entry gets the zone's
    unique ID, so it keeps its entity ID and registry ID, which automations can
    refer to, and its name, area and labels. Return the entity IDs kept.
    """
    priority = {
        setpoint_type: index
        for index, setpoint_type in enumerate(CLIMATE_SETPOINT_PRIORITY)
    }
    candidates: dict[str, tuple[int, er.RegistryEntry]] = {}
    for entry in used:
        target = obsolete[(entry.domain, entry.unique_id)]
        if target is None or target.zone_unique_id is None:
            continue
        rank = priority.get(target.setpoint_type, len(priority))
        current = candidates.get(target.zone_unique_id)
        if current is None or rank < current[0]:
            candidates[target.zone_unique_id] = (rank, entry)

    kept: set[str] = set()
    for zone_unique_id, (_, entry) in candidates.items():
        zone_entity_id = registry.async_get_entity_id(
            Platform.CLIMATE.value, DOMAIN, zone_unique_id
        )
        if zone_entity_id is not None:
            zone_entry = registry.async_get(zone_entity_id)
            if (
                zone_entry is None
                or zone_entry.disabled_by is None
                # Another account that shares the gateway owns it
                or zone_entry.config_entry_id != entry.config_entry_id
            ):
                continue
            registry.async_remove(zone_entity_id)
        registry.async_update_entity(entry.entity_id, new_unique_id=zone_unique_id)
        kept.add(entry.entity_id)
    return kept


def _create_removed_entity_issue(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    entry: er.RegistryEntry,
    translation_key: str,
    *,
    only_when_used: bool,
) -> None:
    """Tell the user an enabled entity was removed, and where it was used."""
    placeholders = {"entity_id": entry.entity_id}
    if items := _references(hass, entry):
        translation_key = f"{translation_key}_used"
        placeholders["items"] = "\n".join(items)
    elif only_when_used:
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"v5_removed_{entry.domain}_{entry.unique_id}",
        config_entry_id=config_entry.entry_id,
        is_fixable=False,
        is_persistent=True,
        learn_more_url=UPGRADE_NOTES_URL,
        severity=ir.IssueSeverity.WARNING,
        translation_key=translation_key,
        translation_placeholders=placeholders,
    )


def _escape_markdown(text: str) -> str:
    """Escape the characters that would break a Markdown link text."""
    return re.sub(r"([\\`*_\[\]])", r"\\\1", text)


def _references(hass: HomeAssistant, entry: er.RegistryEntry) -> list[str]:
    """Return Markdown links to the automations and scripts using an entity.

    Actions can target an entity by its registry ID instead of its entity ID,
    and Home Assistant keeps that ID in the references, so look up both.
    """
    registry = er.async_get(hass)
    items: list[str] = []
    for domain, find in (
        ("automation", automations_with_entity),
        ("script", scripts_with_entity),
    ):
        references = {*find(hass, entry.entity_id), *find(hass, entry.id)}
        for reference in sorted(references):
            state = hass.states.get(reference)
            name = _escape_markdown(state.name if state is not None else reference)
            reference_entry = registry.async_get(reference)
            if reference_entry is not None and reference_entry.unique_id:
                items.append(
                    f"- [{name}](/config/{domain}/edit/{reference_entry.unique_id})"
                )
            else:
                items.append(f"- {name}")
    return items


def is_missing_v5_management_points(
    hass: HomeAssistant, config_entry: ConfigEntry, device: DaikinOnectaDevice
) -> bool:
    """Return whether only the gateway point of a larger v5 gateway is reported.

    Some gateways, such as the HomeHub, really have no other management points.
    """
    points = device.device.management_points
    if any(point.management_point_type != "gateway" for point in points):
        return False
    gateway_identifiers = {device.id, f"{device.id}gateway"}
    for point in points:
        gateway_identifiers.update(
            (
                f"{device.id}{point.embedded_id}",
                management_point_unique_id(device.id, point.embedded_id),
            )
        )
    return any(
        domain == DOMAIN
        and identifier.startswith(device.id)
        and identifier not in gateway_identifiers
        for device_entry in dr.async_entries_for_config_entry(
            dr.async_get(hass), config_entry.entry_id
        )
        for domain, identifier in device_entry.identifiers
    )


def move_entity_to_device(
    hass: HomeAssistant, entity_entry: er.RegistryEntry, device_id: str
) -> None:
    """Move an entity to another device, keeping it disabled.

    Home Assistant enables an entity that was disabled through its device when it
    moves to an enabled device.
    """
    er.async_get(hass).async_update_entity(
        entity_entry.entity_id,
        device_id=device_id,
        disabled_by=(
            er.RegistryEntryDisabler.USER
            if entity_entry.disabled_by is er.RegistryEntryDisabler.DEVICE
            else entity_entry.disabled_by
        ),
    )


def remove_obsolete_v5_devices(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    devices: dict[str, DaikinOnectaDevice],
) -> None:
    """Merge v5 child devices that v6 represents by the gateway device."""
    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)
    for device in devices.values():
        gateway_entry = device_registry.async_get_device_by_identifier(
            (DOMAIN, device.id), config_entry.entry_id
        )
        if gateway_entry is None:
            continue
        obsolete_points = device.device.management_points_by_type("gateway")
        climate_points = device.device.management_points_by_type("climateControl")
        if len(climate_points) == 1:
            # The area of the climate device takes precedence.
            obsolete_points = [*climate_points, *obsolete_points]

        for point in obsolete_points:
            obsolete_entry = device_registry.async_get_device_by_identifier(
                (DOMAIN, management_point_unique_id(device.id, point.embedded_id)),
                config_entry.entry_id,
            )
            if obsolete_entry is None or obsolete_entry.id == gateway_entry.id:
                continue
            # Removing a device also removes its entities, so move them first.
            for entity_entry in er.async_entries_for_device(
                entity_registry, obsolete_entry.id, include_disabled_entities=True
            ):
                move_entity_to_device(hass, entity_entry, gateway_entry.id)
            # Keep the user's organization of the device that disappears.
            gateway_entry = (
                device_registry.async_update_device(
                    gateway_entry.id,
                    area_id=gateway_entry.area_id or obsolete_entry.area_id,
                    labels=gateway_entry.labels | obsolete_entry.labels,
                )
                or gateway_entry
            )
            device_registry.async_remove_device(obsolete_entry.id)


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
                target_unique_id = management_point_unique_id(
                    device.id, point.embedded_id, key
                )
                migrations.setdefault(
                    (
                        "sensor",
                        f"{device.id}_{point.management_point_type}_None_{key}",
                    ),
                    target_unique_id,
                )
                migrations[
                    ("sensor", f"{device.id}_{point.embedded_id}_None_{key}")
                ] = target_unique_id
                migrations.setdefault(
                    (
                        "sensor",
                        f"{device.id}_{point.management_point_type}_sensoryData_{key}",
                    ),
                    management_point_unique_id(
                        device.id, point.embedded_id, "sensory_data", key
                    ),
                )
                migrations[
                    (
                        "sensor",
                        f"{device.id}_{point.embedded_id}_sensoryData_{key}",
                    )
                ] = management_point_unique_id(
                    device.id, point.embedded_id, "sensory_data", key
                )

            _add_legacy_energy_migrations(
                migrations,
                device.id,
                point.embedded_id,
                point.management_point_type,
            )

        for domain in ("binary_sensor", "select", "switch", "update"):
            for entry in entries:
                if entry.domain != domain:
                    continue
                for point in device.device.management_points:
                    embedded_prefix = f"{device.id}_{point.embedded_id}_"
                    if entry.unique_id.startswith(embedded_prefix):
                        suffix = _canonical_legacy_suffix(
                            domain, entry.unique_id.removeprefix(embedded_prefix)
                        )
                        migrations[(domain, entry.unique_id)] = (
                            management_point_unique_id(
                                device.id, point.embedded_id, suffix
                            )
                        )
                for point_type, embedded_ids in points_by_type.items():
                    old_prefix = f"{device.id}_{point_type}_"
                    if entry.unique_id.startswith(old_prefix):
                        suffix = _canonical_legacy_suffix(
                            domain, entry.unique_id.removeprefix(old_prefix)
                        )
                        migrations.setdefault(
                            (domain, entry.unique_id),
                            management_point_unique_id(
                                device.id,
                                embedded_ids[0],
                                suffix,
                            ),
                        )

        for point in device.device.management_points:
            climate_control = point.climate_control
            if climate_control is None:
                continue
            for setpoint_type in CLIMATE_SETPOINT_TYPES.intersection(
                climate_control.setpoint_types
            ):
                migrations[("climate", f"{device.id}_{setpoint_type}")] = (
                    management_point_unique_id(
                        device.id, point.embedded_id, setpoint_type
                    )
                )

        for entry in entries:
            if entry.domain == "water_heater" and entry.unique_id == device.id:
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


def _canonical_legacy_suffix(domain: str, suffix: str) -> str:
    """Return the canonical suffix for a legacy platform unique ID."""
    if domain == Platform.BINARY_SENSOR and suffix.startswith("None_"):
        return suffix.removeprefix("None_")
    if domain == Platform.UPDATE and suffix == "firmware_update":
        return "firmware"
    return suffix


def _add_legacy_energy_migrations(
    migrations: dict[tuple[str, str], str],
    device_id: str,
    embedded_id: str,
    management_point_type: str,
) -> None:
    """Add v5 energy IDs using both type- and embedded-ID formats."""
    for legacy_period, period in {
        "d": "day",
        "w": "week",
        "monthly": "month",
        "m": "year",
    }.items():
        period_suffix = ENERGY_AGGREGATE_PERIODS[period].unique_id_suffix
        for data_type in ("consumption", "output"):
            for source in ("electrical", "gas", "thermal"):
                for operation_mode in ("heating", "cooling"):
                    target_unique_id = management_point_unique_id(
                        device_id,
                        embedded_id,
                        source,
                        operation_mode,
                        period_suffix,
                        data_type,
                    )
                    legacy_type_id = (
                        f"{device_id}_{management_point_type}_{source}_"
                        f"{operation_mode}_{legacy_period}"
                    )
                    migrations.setdefault(("sensor", legacy_type_id), target_unique_id)
                    legacy_embedded_id = (
                        f"{device_id}_{embedded_id}_{source}_{operation_mode}_"
                        f"{legacy_period}_{data_type}"
                    )
                    migrations[("sensor", legacy_embedded_id)] = target_unique_id
