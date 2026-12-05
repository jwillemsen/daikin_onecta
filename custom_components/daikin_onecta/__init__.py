"""Platform for the Daikin AC."""

import logging

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import DOMAIN as HOMEASSISTANT_DOMAIN, HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import (
    config_entry_oauth2_flow,
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.config_entry_oauth2_flow import (
    ImplementationUnavailableError,
)
from homeassistant.helpers.device_registry import AnyDeviceEntry, ChildDeviceEntry
from homeassistant.helpers.typing import ConfigType

from daikin_onecta import OnectaAccessTokenError, get_account_id

from .const import DOMAIN, PENDING_V5_CLEANUP_GATEWAY_IDS
from .coordinator import DaikinOnectaConfigEntry, OnectaDataUpdateCoordinator
from .device import DaikinOnectaDevice
from .migration import migrate_account_entity_unique_ids
from .services import async_setup_services
from .statistics import EnergyStatisticsImporter
from .utils import (
    account_device_identifier,
    account_identifier,
    management_point_unique_id,
)

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CLIMATE,
    Platform.FAN,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.UPDATE,
    Platform.WATER_HEATER,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

_LOGGER = logging.getLogger(__name__)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up integration-wide actions."""
    async_setup_services(hass)
    return True


async def async_setup_entry(
    hass: HomeAssistant, config_entry: DaikinOnectaConfigEntry
) -> None:
    """Establish connection with Daikin."""
    try:
        implementation = (
            await config_entry_oauth2_flow.async_get_config_entry_implementation(
                hass, config_entry
            )
        )
    except ImplementationUnavailableError as err:
        raise ConfigEntryNotReady(
            translation_domain=HOMEASSISTANT_DOMAIN,
            translation_key="oauth2_implementation_unavailable",
        ) from err

    coordinator = OnectaDataUpdateCoordinator(hass, config_entry, implementation)
    config_entry.runtime_data = coordinator

    await config_entry.runtime_data.async_config_entry_first_refresh()
    coordinator.async_register_devices()

    config_entry.async_on_unload(config_entry.add_update_listener(update_listener))

    importer = EnergyStatisticsImporter(hass, config_entry, coordinator)
    config_entry.async_on_unload(
        coordinator.async_add_listener(importer.async_schedule_import)
    )
    importer.async_schedule_import()

    await hass.config_entries.async_forward_entry_setups(config_entry, PLATFORMS)


async def update_listener(
    hass: HomeAssistant, config_entry: DaikinOnectaConfigEntry
) -> None:
    """Apply changed polling options without reloading the entry."""
    config_entry.runtime_data.update_settings(config_entry)


async def async_migrate_entry(
    hass: HomeAssistant, config_entry: DaikinOnectaConfigEntry
) -> bool:
    """Migrate config entries and account entities created before v6."""
    if config_entry.version != 1:
        return False

    if config_entry.minor_version < 2 or config_entry.unique_id is None:
        try:
            account_id = get_account_id(config_entry.data["token"]["access_token"])
        except KeyError, OnectaAccessTokenError:
            _LOGGER.exception(
                "Failed to read the account ID from the OAuth token during migration"
            )
            return False
        hass.config_entries.async_update_entry(config_entry, unique_id=account_id)
    else:
        account_id = str(config_entry.unique_id)

    if config_entry.minor_version < 4:
        migrate_account_entity_unique_ids(hass, config_entry, account_id)
        hass.config_entries.async_update_entry(config_entry, minor_version=4)

    return True


async def async_unload_entry(
    hass: HomeAssistant, config_entry: DaikinOnectaConfigEntry
) -> None:
    """Unload a config entry."""
    await hass.config_entries.async_unload_platforms_or_raise(config_entry, PLATFORMS)


def _daikin_device_identifiers(device_entry: AnyDeviceEntry) -> list[str]:
    """Return the Daikin identifiers of a registry device.

    A gateway device can have several when version 5 merged a gateway that Daikin
    replaced under a new ID.
    """
    return sorted(
        identifier
        for domain, identifier in device_entry.identifiers
        if domain == DOMAIN
    )


async def async_remove_config_entry_device(
    hass: HomeAssistant,
    config_entry: DaikinOnectaConfigEntry,
    device_entry: AnyDeviceEntry,
) -> bool:
    """Allow removal of empty child devices or devices absent from the account."""
    if config_entry.state is not ConfigEntryState.LOADED:
        return False
    identifiers = _daikin_device_identifiers(device_entry)
    account_id = account_identifier(config_entry)
    if not identifiers or account_device_identifier(account_id) in identifiers:
        return False

    parent_device_id = (
        device_entry.parent_device_id
        if isinstance(device_entry, ChildDeviceEntry)
        else device_entry.via_device_id
    )
    if parent_device_id is not None:
        parent_device = dr.async_get(hass).async_get(
            parent_device_id, include_child_devices=False
        )
        if parent_device is None:
            return False
        child_point = next(
            (
                (parent_gateway_id, identifier.removeprefix(child_prefix))
                for parent_gateway_id in _daikin_device_identifiers(parent_device)
                for identifier in identifiers
                if identifier.startswith(
                    child_prefix := management_point_unique_id(parent_gateway_id, "")
                )
            ),
            None,
        )
        if child_point is None:
            return False
        if not er.async_entries_for_device(
            er.async_get(hass), device_entry.id, include_disabled_entities=True
        ):
            return config_entry.runtime_data.last_update_success
        return await _async_gateway_or_point_confirmed_absent(
            config_entry, *child_point
        )

    coordinator = config_entry.runtime_data
    if _any_gateway_present(coordinator, identifiers):
        return False
    for gateway_id in identifiers:
        if not await _async_gateway_or_point_confirmed_absent(config_entry, gateway_id):
            return False
    # A poll during a later lookup may have restored an earlier gateway.
    if _any_gateway_present(coordinator, identifiers):
        return False
    for gateway_id in identifiers:
        _remove_pending_v5_cleanup_gateway_id(hass, config_entry, gateway_id)
    return True


def _any_gateway_present(
    coordinator: OnectaDataUpdateCoordinator, gateway_ids: list[str]
) -> bool:
    """Return whether the latest poll included one of the gateways."""
    devices = coordinator.data or {}
    return any(
        gateway_id in devices and devices[gateway_id].present_in_cloud
        for gateway_id in gateway_ids
    )


async def _async_gateway_or_point_confirmed_absent(
    config_entry: DaikinOnectaConfigEntry,
    gateway_id: str,
    embedded_id: str | None = None,
) -> bool:
    """Check current data and Sites before allowing device removal."""
    coordinator = config_entry.runtime_data
    if not coordinator.last_update_success:
        return False

    if (
        result := _cached_device_removal_result(coordinator, gateway_id, embedded_id)
    ) is not None:
        return result

    site_lookup = await coordinator.async_get_site_lookup(start_reauth=True)
    if (
        config_entry.state is not ConfigEntryState.LOADED
        or config_entry.runtime_data is not coordinator
    ):
        return False
    if (
        site_lookup.gateway_membership(gateway_id) is not False
        or not coordinator.last_update_success
    ):
        return False

    # Polling may restore the gateway while the Sites request is in flight.
    if (
        result := _cached_device_removal_result(coordinator, gateway_id, embedded_id)
    ) is not None:
        return result
    return True


def _remove_pending_v5_cleanup_gateway_id(
    hass: HomeAssistant,
    config_entry: DaikinOnectaConfigEntry,
    gateway_id: str,
) -> None:
    """Stop waiting to migrate a gateway confirmed removed from the account."""
    pending_ids = set(config_entry.data.get(PENDING_V5_CLEANUP_GATEWAY_IDS, ()))
    if gateway_id not in pending_ids:
        return
    pending_ids.remove(gateway_id)
    entry_data = dict(config_entry.data)
    if pending_ids:
        entry_data[PENDING_V5_CLEANUP_GATEWAY_IDS] = sorted(pending_ids)
    else:
        entry_data.pop(PENDING_V5_CLEANUP_GATEWAY_IDS, None)
    hass.config_entries.async_update_entry(config_entry, data=entry_data)


def _cached_device_removal_result(
    coordinator: OnectaDataUpdateCoordinator,
    gateway_id: str,
    embedded_id: str | None,
) -> bool | None:
    """Return a removal result when the gateway is present in the latest poll."""
    device = (coordinator.data or {}).get(gateway_id)
    if device is None or not device.present_in_cloud:
        return None
    if embedded_id is not None and (
        not device.available or not device.device.management_points
    ):
        return False
    return _management_point_is_absent(device, embedded_id)


def _management_point_is_absent(
    device: DaikinOnectaDevice, embedded_id: str | None
) -> bool:
    """Return whether the requested point is absent from a present gateway."""
    return embedded_id is not None and device.management_point(embedded_id) is None
