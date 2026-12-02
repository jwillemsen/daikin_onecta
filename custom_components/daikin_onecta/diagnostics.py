"""Diagnostics support for Daikin Onecta."""

from hashlib import sha256
import secrets
from typing import Any

from homeassistant.components.diagnostics import REDACTED, async_redact_data
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntry

from .const import DOMAIN, PENDING_V5_CLEANUP_GATEWAY_IDS
from .coordinator import DaikinOnectaConfigEntry
from .device import DaikinOnectaDevice
from .utils import management_point_unique_id

TO_REDACT = {
    "access_token",
    "countryCode",
    "country_code",
    "discovery_keys",
    "embeddedId",
    "embedded_id",
    "entry_id",
    "gatewayDevices",
    "gateway_device_ids",
    "id",
    "ipAddress",
    "latitude",
    "longitude",
    "macAddress",
    "mac_address",
    "name",
    PENDING_V5_CLEANUP_GATEWAY_IDS,
    "placeID",
    "place_id",
    "refresh_token",
    "serialNumber",
    "serial_number",
    "sgtin",
    "ssid",
    "token",
    "title",
    "unique_id",
    "users",
    "wifiConnectionSSID",
}

REDACTED_SENSOR_TRANSLATION_KEYS = {
    "ipaddress",
    "sgtin",
    "ssid",
    "wificonnectionssid",
}


def _entity_diagnostics(
    hass: HomeAssistant,
    entry: DaikinOnectaConfigEntry,
    device_id: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Return registry and state details for all entities of an entry."""
    entity_registry = er.async_get(hass)
    entities: dict[str, dict[str, Any]] = {}
    entity_entries = er.async_entries_for_config_entry(entity_registry, entry.entry_id)
    if device_id is not None:
        entity_entries = [
            entity_entry
            for entity_entry in entity_entries
            if entity_entry.device_id == device_id
        ]
    for index, entity_entry in enumerate(
        sorted(entity_entries, key=lambda entity_entry: entity_entry.entity_id)
    ):
        state = hass.states.get(entity_entry.entity_id)
        entity_info: dict[str, Any] = {
            "unique_id": entity_entry.unique_id,
            "platform": entity_entry.platform,
            "disabled": entity_entry.disabled,
            "translation_key": entity_entry.translation_key,
        }
        if state is not None:
            entity_info["state"] = (
                REDACTED
                if entity_entry.translation_key in REDACTED_SENSOR_TRANSLATION_KEYS
                else state.state
            )
            attributes = dict(state.attributes)
            attributes.pop("friendly_name", None)
            entity_info["attributes"] = async_redact_data(attributes, TO_REDACT)
        entities[f"entity_{index}"] = entity_info
    return entities


def _gateway_for_device(
    device_entry: DeviceEntry,
    devices: dict[str, DaikinOnectaDevice],
) -> DaikinOnectaDevice | None:
    """Return the Daikin gateway that owns a registry device."""
    identifiers = {
        identifier
        for domain, identifier in device_entry.identifiers
        if domain == DOMAIN
    }
    for gateway_id, device in devices.items():
        if gateway_id in identifiers or any(
            management_point_unique_id(gateway_id, point.embedded_id) in identifiers
            for point in device.device.management_points
        ):
            return device
    return None


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: DaikinOnectaConfigEntry,
) -> dict[str, Any]:
    """Return diagnostics with account Sites context."""
    coordinator = entry.runtime_data
    site_lookup = await coordinator.async_get_site_lookup(use_cache=True)
    if (err := site_lookup.error) is not None:
        site_diagnostics: dict[str, Any] = {
            "error": {
                "type": type(err).__name__,
                "status": getattr(err, "status", None),
            }
        }
    else:
        salt = secrets.token_bytes(16)
        site_diagnostics = {
            "data": [site.to_dict() for site in site_lookup.sites],
            "gateway_membership": [
                {
                    "gateway_id_hash": sha256(salt + device.id.encode()).hexdigest()[
                        :8
                    ],
                    "linked_to_site": site_lookup.gateway_membership(device.id),
                }
                for device in (coordinator.data or {}).values()
            ],
        }

    return async_redact_data(
        {
            "config_entry": entry.as_dict(),
            "coordinator": {
                "last_update_success": coordinator.last_update_success,
                "rate_limits": coordinator.rate_limits,
            },
            "entities": _entity_diagnostics(hass, entry),
            "sites": site_diagnostics,
            "devices": [
                device.device.to_dict() for device in (coordinator.data or {}).values()
            ],
        },
        TO_REDACT,
    )


async def async_get_device_diagnostics(
    hass: HomeAssistant,
    entry: DaikinOnectaConfigEntry,
    device: DeviceEntry,
) -> dict[str, Any]:
    """Return diagnostics for a gateway or one of its child devices."""
    coordinator = entry.runtime_data
    gateway = _gateway_for_device(device, coordinator.data or {})
    return async_redact_data(
        {
            "device": gateway.device.to_dict() if gateway is not None else None,
            "coordinator": {
                "last_update_success": coordinator.last_update_success,
                "rate_limits": coordinator.rate_limits,
            },
            "options": dict(entry.options),
            "oauth2_token_valid": coordinator.session.valid_token,
            "entities": _entity_diagnostics(hass, entry, device.id),
        },
        TO_REDACT,
    )
