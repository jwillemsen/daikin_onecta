"""Coordinator for Daikin Onecta integration."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta, tzinfo
import logging
from math import ceil
import random
from typing import Never, cast, override

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    HomeAssistantError,
    OAuth2TokenRequestBaseError,
    OAuth2TokenRequestReauthError,
)
from homeassistant.helpers import (
    config_entry_oauth2_flow,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import (
    CONNECTION_NETWORK_MAC,
    ChildDeviceInfo,
    DeviceInfo,
)
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
    UpdateFailedUnreachable,
)
from homeassistant.util import dt as dt_util

from daikin_onecta import Site
from daikin_onecta.client import OnectaClient
from daikin_onecta.exceptions import (
    OnectaApiError,
    OnectaAuthenticationError,
    OnectaConnectionError,
    OnectaError,
    OnectaRateLimitError,
    OnectaRequestError,
    OnectaResponseError,
)
from daikin_onecta.models import GatewayDevice
from daikin_onecta.rate_limit import RateLimit

from .const import CONFIG_ENTRY_MINOR_VERSION, DOMAIN, PENDING_V5_CLEANUP_GATEWAY_IDS
from .device import DaikinOnectaDevice, management_point_device_info
from .migration import (
    find_replaced_gateways,
    is_missing_v5_management_points,
    legacy_gateway_ids_for_cleanup,
    migrate_legacy_registry_entries,
    migrate_replaced_gateways,
    move_entity_to_device,
    remove_obsolete_v5_devices,
    remove_obsolete_v5_entities,
)
from .utils import management_point_unique_id

_LOGGER = logging.getLogger(__name__)

_HIGH_SCAN_INTERVAL = timedelta(minutes=10)
_LOW_SCAN_INTERVAL = timedelta(minutes=30)
_HIGH_SCAN_START = time(7)
_LOW_SCAN_START = time(22)
_SITES_DIAGNOSTICS_CACHE_DURATION = timedelta(hours=6)
_DEFAULT_DAILY_CALL_LIMIT = 200
_POLLING_BUDGET_FRACTION = 0.55
_MINIMUM_POLL_INTERVAL = timedelta(minutes=3)
_POLLING_SCHEDULE_OPTION_KEYS = (
    "high_scan_interval",
    "low_scan_interval",
    "high_scan_start",
    "low_scan_start",
    "scan_ignore",
)

type DaikinOnectaConfigEntry = ConfigEntry[OnectaDataUpdateCoordinator]


def gateway_site_membership(sites: list[Site], gateway_device_id: str) -> bool | None:
    """Return membership without assuming an incomplete site response is empty."""
    # An empty response cannot confirm absence; users can remove the config entry.
    if not sites:
        return None
    membership = [site.has_gateway_device(gateway_device_id) for site in sites]
    if True in membership:
        return True
    return None if None in membership else False


@dataclass(frozen=True)
class SiteLookupResult:
    """Contain an account Sites response and its gateway membership lookup."""

    sites: list[Site]
    error: Exception | None = None

    def gateway_membership(self, gateway_device_id: str) -> bool | None:
        """Return unknown when the Sites request failed."""
        if self.error is not None:
            return None
        return gateway_site_membership(self.sites, gateway_device_id)


class OnectaDataUpdateCoordinator(DataUpdateCoordinator[dict[str, DaikinOnectaDevice]]):
    """Class to manage fetching data from the API."""

    config_entry: DaikinOnectaConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: DaikinOnectaConfigEntry,
        implementation: config_entry_oauth2_flow.AbstractOAuth2BaseImplementation,
    ) -> None:
        """Initialize."""
        self.config_entry = config_entry
        self.session = config_entry_oauth2_flow.OAuth2Session(
            hass, config_entry, implementation
        )
        self._client = OnectaClient(
            async_get_clientsession(hass), self.async_get_access_token
        )
        self._last_patch_call: datetime | None = None
        self._polling_backoff_until: datetime | None = None
        self._cloud_lock = asyncio.Lock()
        self._cloud_update_sequence = 0
        self._manual_refresh_previous_sequences: list[int] = []
        self._unsub_post_write_refresh: CALLBACK_TYPE | None = None
        self._sites_cache: tuple[datetime, list[Site]] | None = None
        self._last_budget_adjustment: (
            tuple[timedelta, timedelta, timedelta, timedelta, int] | None
        ) = None
        self._polling_schedule_options = self._polling_schedule_settings(config_entry)

        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=self._determine_update_interval(),
        )

    def update_settings(self, config_entry: DaikinOnectaConfigEntry) -> None:
        """Apply updated polling options."""
        polling_schedule_options = self._polling_schedule_settings(config_entry)
        options_changed = polling_schedule_options != self._polling_schedule_options
        self._polling_schedule_options = polling_schedule_options
        self.update_interval = self._determine_update_interval()
        if options_changed and self.last_update_success:
            # This public coordinator API also resets the existing poll timer.
            self.async_set_updated_data(self.data)
        else:
            self.async_update_listeners()
        if options_changed and self._unsub_post_write_refresh is not None:
            self.schedule_post_write_refresh()

    @staticmethod
    def _polling_schedule_settings(
        config_entry: DaikinOnectaConfigEntry,
    ) -> tuple[object, ...]:
        """Return options that affect the coordinator's polling timer."""
        return tuple(
            config_entry.options.get(key) for key in _POLLING_SCHEDULE_OPTION_KEYS
        )

    def _post_write_cooldown(self) -> timedelta:
        """Return the configured delay before polling after a write."""
        return timedelta(seconds=self.config_entry.options.get("scan_ignore", 30))

    @property
    def client(self) -> OnectaClient:
        """Return the underlying Onecta client."""
        return self._client

    @property
    def rate_limits(self) -> dict[str, int | None]:
        """Return rate-limit values keyed by their entity and diagnostics fields."""
        rate_limit = self._client.rate_limit
        return {
            "minute": rate_limit.minute_limit,
            "day": rate_limit.day_limit,
            "remaining_minutes": rate_limit.minute_remaining,
            "remaining_day": rate_limit.day_remaining,
            "retry_after": rate_limit.retry_after,
            "ratelimit_reset": rate_limit.reset,
        }

    @property
    def rate_limit_retry_at(self) -> datetime | None:
        """Return when Daikin allows cloud requests again after a rate limit."""
        if (
            self._polling_backoff_until is None
            or self._polling_backoff_until <= dt_util.utcnow()
        ):
            return None
        return self._polling_backoff_until

    async def async_get_access_token(self) -> str:
        """Return a valid OAuth access token."""
        await self.session.async_ensure_token_valid()
        return cast("str", self.session.token["access_token"])

    async def async_manual_refresh(self) -> bool:
        """Refresh immediately unless Daikin has asked us to wait."""
        if remaining := self._manual_refresh_defer_remaining():
            self._raise_manual_refresh_deferred(remaining)
        previous_sequence = self._cloud_update_sequence
        self._manual_refresh_previous_sequences.append(previous_sequence)
        try:
            await self.async_refresh()
        finally:
            self._manual_refresh_previous_sequences.remove(previous_sequence)
        if self._cloud_update_sequence == previous_sequence and (
            remaining := self._manual_refresh_defer_remaining()
        ):
            self._raise_manual_refresh_deferred(remaining)
        return self._cloud_update_sequence > previous_sequence

    def _manual_refresh_defer_remaining(self) -> timedelta | None:
        """Return the longest restriction that currently defers a refresh."""
        restrictions = tuple(
            remaining
            for remaining in (
                self._polling_backoff_remaining(),
                self._post_write_cooldown_remaining(),
            )
            if remaining is not None
        )
        return max(restrictions, default=None)

    @staticmethod
    def _raise_manual_refresh_deferred(remaining: timedelta) -> Never:
        """Raise the translated error when a manual refresh is deferred."""
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="manual_refresh_deferred",
            translation_placeholders={"seconds": str(ceil(remaining.total_seconds()))},
        )

    def _manual_refresh_satisfied(self) -> bool:
        """Return whether another poll satisfied a pending manual refresh."""
        return any(
            self._cloud_update_sequence > previous_sequence
            for previous_sequence in self._manual_refresh_previous_sequences
        )

    def _handle_replaced_gateways(
        self, cloud_devices: list[GatewayDevice], *, entities_loaded: bool
    ) -> list[GatewayDevice]:
        """Keep the devices and entities of gateways that got a new ID.

        Loaded entities can't change their unique ID, so reload the entry and leave
        the new gateways out until then.
        """
        replaced = find_replaced_gateways(self.hass, self.config_entry, cloud_devices)
        if not replaced:
            return cloud_devices
        if not entities_loaded:
            migrate_replaced_gateways(self.hass, self.config_entry, replaced)
            return cloud_devices
        _LOGGER.info("Daikin replaced the ID of a gateway; reloading the integration")
        self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)
        new_ids = set(replaced.values())
        return [device for device in cloud_devices if device.id not in new_ids]

    def _pending_v5_cleanup_ids(
        self, cloud_device_ids: set[str]
    ) -> tuple[set[str], bool]:
        """Return gateways awaiting v5 registry migration and cleanup."""
        pending_ids = set(
            self.config_entry.data.get(PENDING_V5_CLEANUP_GATEWAY_IDS, ())
        )
        migration_pending = self.config_entry.minor_version < CONFIG_ENTRY_MINOR_VERSION
        if migration_pending:
            pending_ids.update(
                legacy_gateway_ids_for_cleanup(self.hass, self.config_entry)
            )
            pending_ids.update(cloud_device_ids)
        return pending_ids, migration_pending

    def _migrate_ready_gateways(
        self,
        devices: dict[str, DaikinOnectaDevice],
        cloud_device_ids: set[str],
        pending_cleanup_ids: set[str],
        newly_present_ids: set[str],
    ) -> None:
        """Migrate gateways only after management points become available."""
        migration_ids = {
            device_id
            for device_id in cloud_device_ids
            if devices[device_id].device.management_points
            and (device_id in pending_cleanup_ids or device_id in newly_present_ids)
        }
        if not migration_ids:
            return
        migrate_legacy_registry_entries(
            self.hass,
            self.config_entry,
            {device_id: devices[device_id] for device_id in migration_ids},
        )

    def _post_write_cooldown_remaining(self) -> timedelta | None:
        """Return the remaining post-write cooldown, if any."""
        if self._last_patch_call is None:
            return None
        remaining = self._post_write_cooldown() - (
            dt_util.utcnow() - self._last_patch_call
        )
        return remaining if remaining > timedelta(0) else None

    async def _async_get_cloud_devices(self) -> list[GatewayDevice] | None:
        """Get typed device data from the Daikin cloud, respecting cooldown."""
        async with self._cloud_lock:
            if self._polling_backoff_remaining() is not None:
                return None
            if self._post_write_cooldown_remaining() is not None:
                return None
            if self._manual_refresh_satisfied():
                return None
            try:
                devices = await self._client.get_gateway_devices()
            except OnectaRateLimitError as err:
                self._set_polling_backoff(err.retry_after)
                raise
            self._cloud_update_sequence += 1
            return devices

    async def async_get_sites(self, *, use_cache: bool = False) -> list[Site]:
        """Return account sites unless Daikin's rate-limit backoff is active.

        Diagnostics may reuse a recent result because the Sites request also
        consumes the account's cloud quota. Device-removal checks stay fresh.
        """
        async with self._cloud_lock:
            if use_cache and self._sites_cache is not None:
                cached_at, sites = self._sites_cache
                if dt_util.utcnow() - cached_at < _SITES_DIAGNOSTICS_CACHE_DURATION:
                    return sites
            if remaining := self._polling_backoff_remaining():
                # Keep the shared polling backoff in force for explicit Sites
                # lookups too; manual refreshes respect the same backoff.
                raise OnectaRateLimitError(
                    RateLimit(retry_after=ceil(remaining.total_seconds())),
                    method="GET",
                    path="/v1/sites",
                )
            try:
                sites = await self._client.get_sites()
            except OnectaRateLimitError as err:
                self._set_polling_backoff(err.retry_after)
                raise
            else:
                self._sites_cache = (dt_util.utcnow(), sites)
                return sites

    async def async_get_site_lookup(
        self, *, use_cache: bool = False, start_reauth: bool = False
    ) -> SiteLookupResult:
        """Get Sites and normalize expected lookup failures for callers."""
        try:
            sites = await self.async_get_sites(use_cache=use_cache)
        except OnectaAuthenticationError as err:
            if start_reauth and err.status == 401:
                self.config_entry.async_start_reauth(self.hass)
            return SiteLookupResult([], err)
        except (
            OAuth2TokenRequestBaseError,
            OnectaError,
            TimeoutError,
        ) as err:
            return SiteLookupResult([], err)
        return SiteLookupResult(sites)

    def _polling_backoff_remaining(self) -> timedelta | None:
        """Return the remaining polling backoff, if any."""
        if self._polling_backoff_until is None:
            return None
        remaining = self._polling_backoff_until - dt_util.utcnow()
        if remaining <= timedelta(0):
            self._polling_backoff_until = None
            _LOGGER.info("Daikin polling rate-limit backoff ended")
            return None
        return timedelta(seconds=ceil(remaining.total_seconds()))

    async def async_execute_command(
        self, command: Callable[[OnectaClient], Awaitable[None]]
    ) -> bool:
        """Run a cloud command and retain failure context in debug logging."""
        async with self._cloud_lock:
            try:
                await command(self._client)
            except OnectaAuthenticationError as err:
                if err.status == 401:
                    _LOGGER.debug(
                        "Daikin request %s %s failed authentication with HTTP %s",
                        err.method,
                        err.path,
                        err.status,
                    )
                    self.config_entry.async_start_reauth(self.hass)
                else:
                    _LOGGER.debug(
                        "Daikin request %s %s was not authorized with HTTP %s",
                        err.method,
                        err.path,
                        err.status,
                    )
                return False
            except OnectaRateLimitError as err:
                self._set_polling_backoff(err.retry_after)
                _LOGGER.debug(
                    "Daikin request %s %s was rate limited; retry after %s seconds",
                    err.method,
                    err.path,
                    err.retry_after,
                )
                return False
            except OnectaConnectionError as err:
                _LOGGER.debug(
                    "Daikin request %s %s failed to connect: %s",
                    err.method,
                    err.path,
                    err,
                )
                return False
            except OnectaApiError as err:
                _LOGGER.debug(
                    "Daikin request %s %s failed with HTTP %s",
                    err.method,
                    err.path,
                    err.status,
                )
                return False
            except OnectaRequestError as err:
                _LOGGER.debug(
                    "Daikin request %s %s failed: %s", err.method, err.path, err
                )
                return False
            except OAuth2TokenRequestBaseError as err:
                _LOGGER.debug(
                    "Daikin OAuth token request failed with %s",
                    type(err).__name__,
                )
                return False
            except TimeoutError:
                _LOGGER.debug("Daikin request timed out")
                return False
            had_polling_backoff = self._polling_backoff_remaining() is not None
            self._polling_backoff_until = None
            self._last_patch_call = dt_util.utcnow()
            if had_polling_backoff or self._unsub_post_write_refresh is not None:
                self.schedule_post_write_refresh()
            return True

    def schedule_post_write_refresh(self) -> None:
        """Request cloud state after a successful write's cooldown."""
        self._cancel_post_write_refresh()
        refresh_at = (
            self._last_patch_call + self._post_write_cooldown()
            if self._last_patch_call is not None
            else dt_util.utcnow() + self._post_write_cooldown()
        )
        self._unsub_post_write_refresh = async_track_point_in_utc_time(
            self.hass,
            self._async_post_write_refresh,
            max(dt_util.utcnow(), refresh_at),
        )

    def _set_polling_backoff(self, retry_after: float | None) -> None:
        """Retain Daikin's Retry-After deadline for every later refresh."""
        if retry_after is None or retry_after <= 0:
            return
        now = dt_util.utcnow()
        was_active = (
            self._polling_backoff_until is not None
            and self._polling_backoff_until > now
        )
        retry_at = now + timedelta(seconds=retry_after)
        if (
            self._polling_backoff_until is None
            or retry_at > self._polling_backoff_until
        ):
            self._polling_backoff_until = retry_at
            # Publish the new deadline now; refreshes wait until it passes.
            self.async_update_listeners()
            if not was_active:
                _LOGGER.info(
                    "Daikin rate-limited cloud requests; polling paused for %s seconds",
                    ceil(retry_after),
                )

    async def _async_post_write_refresh(self, _now: datetime) -> None:
        """Refresh after the successful write cooldown expires."""
        self._unsub_post_write_refresh = None
        if self.config_entry.pref_disable_polling:
            return
        await self.async_refresh()

    @callback
    def _cancel_post_write_refresh(self) -> None:
        """Cancel a pending post-write refresh."""
        if self._unsub_post_write_refresh is not None:
            self._unsub_post_write_refresh()
            self._unsub_post_write_refresh = None

    @override
    async def async_shutdown(self) -> None:
        """Cancel the post-write refresh timer when shutting down."""
        self._cancel_post_write_refresh()
        await super().async_shutdown()

    def async_register_devices(self) -> None:
        """Register all gateways before forwarding platform setup."""
        for device in (self.data or {}).values():
            self._async_register_device(device)

    def _gateway_connections(self, device: DaikinOnectaDevice) -> set[tuple[str, str]]:
        """Return the MAC connection unless another current gateway owns it.

        Home Assistant merges devices that share a connection. Gateways that are
        gone hand their MAC address over to the current one.
        """
        if not (mac_address := device.device.mac_address):
            return set()
        connection = (CONNECTION_NETWORK_MAC, dr.format_mac(mac_address))
        registry = dr.async_get(self.hass)
        owner = registry.async_get_device_by_connection(
            connection, self.config_entry.entry_id
        )
        if owner is None or (DOMAIN, device.id) in owner.identifiers:
            return {connection}
        devices = self.data_or_none or {}
        if any(
            domain == DOMAIN
            and identifier in devices
            and devices[identifier].present_in_cloud
            for domain, identifier in owner.identifiers
        ):
            return set()
        registry.async_update_device(
            owner.id, new_connections=owner.connections - {connection}
        )
        return {connection}

    def _async_register_device(self, device: DaikinOnectaDevice) -> None:
        """Refresh gateway metadata in the Home Assistant device registry."""
        gateway = device.device
        registry = dr.async_get(self.hass)
        existing_entry = registry.async_get_device_by_identifier(
            (DOMAIN, device.id), self.config_entry.entry_id
        )
        if (
            existing_entry is not None
            and not gateway.management_points
            and er.async_entries_for_device(
                er.async_get(self.hass),
                existing_entry.id,
                include_disabled_entities=True,
            )
        ):
            # An offline gateway can lack the points that hold its metadata. One
            # that never had any points has no entities either.
            device.ha_device_id = existing_entry.id
            return
        connections = self._gateway_connections(device)
        model, serial_number, sw_version = device.gateway_metadata
        if existing_entry is not None and existing_entry.connections != connections:
            registry.async_update_device(existing_entry.id, new_connections=connections)
        gateway_entry = registry.async_get_or_create(
            config_entry_id=self.config_entry.entry_id,
            identifiers={(DOMAIN, device.id)},
            connections=connections,
            manufacturer="Daikin",
            model=model,
            model_id=gateway.device_model,
            name=device.name,
            serial_number=serial_number,
            sw_version=sw_version,
        )
        device.ha_device_id = gateway_entry.id

        # Physical management points can have independent software versions, but
        # the lightweight child-device API is intended for logical zones and does
        # not support a sw_version field.
        for management_point in gateway.management_points:
            if management_point.management_point_type in {"gateway", "climateControl"}:
                continue
            device_info = management_point_device_info(
                device, management_point.embedded_id
            )
            if isinstance(device_info, DeviceInfo):
                registry.async_get_or_create_from_info(
                    config_entry_id=self.config_entry.entry_id,
                    device_info=device_info,
                )

        climate_points = gateway.management_points_by_type("climateControl")
        climate_point_device_ids: dict[str, str] = {}
        # Climate zones use the gateway device when there is one zone and child
        # devices when there are multiple. Reconcile existing entity entries
        # because HA does not refresh their device association when a new zone is
        # discovered.
        if len(climate_points) > 1:
            for management_point in climate_points:
                device_info = management_point_device_info(
                    device, management_point.embedded_id
                )
                if not isinstance(device_info, ChildDeviceInfo):
                    continue
                child_device = registry.async_get_or_create_child_from_info(
                    config_entry_id=self.config_entry.entry_id,
                    device_info=device_info,
                )
                climate_point_device_ids[management_point.embedded_id] = child_device.id

        entity_registry = er.async_get(self.hass)
        entity_entries = er.async_entries_for_config_entry(
            entity_registry, self.config_entry.entry_id
        )
        for management_point in climate_points:
            target_device_id = climate_point_device_ids.get(
                management_point.embedded_id, gateway_entry.id
            )
            unique_id_prefix = f"{management_point_unique_id(device.id, management_point.embedded_id)}_"
            for entity_entry in entity_entries:
                if (
                    entity_entry.unique_id.startswith(unique_id_prefix)
                    and entity_entry.device_id != target_device_id
                ):
                    move_entity_to_device(self.hass, entity_entry, target_device_id)

    @property
    def cloud_update_sequence(self) -> int:
        """Identify fresh cloud responses separately from local write notifications."""
        return self._cloud_update_sequence

    @override
    async def _async_update_data(self) -> dict[str, DaikinOnectaDevice]:
        """Fetch the latest device state from Daikin."""
        previous_devices = self.data_or_none
        # Keep using an empty dict already held by the coordinator, so platforms
        # see gateways as soon as they are added.
        devices = {} if previous_devices is None else previous_devices
        if (remaining := self._polling_backoff_remaining()) is not None:
            self.update_interval = remaining
            if not self.last_update_success or previous_devices is None:
                raise UpdateFailed(
                    translation_domain=DOMAIN,
                    translation_key="rate_limit_exceeded",
                    retry_after=remaining.total_seconds(),
                )
            return devices

        if (remaining := self._post_write_cooldown_remaining()) is not None:
            self.update_interval = remaining
            if not self.last_update_success:
                raise UpdateFailed(
                    translation_domain=DOMAIN,
                    translation_key="refresh_deferred",
                    retry_after=remaining.total_seconds(),
                )
        else:
            # Restore the normal polling interval before fetching. If the
            # request fails, retries must not remain at the cooldown cadence.
            self.update_interval = self._determine_update_interval()
            try:
                cloud_devices = await self._async_get_cloud_devices()
            except OAuth2TokenRequestReauthError as err:
                # Convert reauth failures so the coordinator notifies entities
                # that their state is no longer current.
                raise ConfigEntryAuthFailed(
                    translation_domain=DOMAIN,
                    translation_key="authentication_failed",
                ) from err
            except OnectaRateLimitError as err:
                remaining = self._polling_backoff_remaining()
                if (
                    remaining is not None
                    and self.last_update_success
                    and previous_devices is not None
                ):
                    # Preserve known-good entities while every refresh waits
                    # for Daikin's Retry-After deadline.
                    self.update_interval = remaining
                    _LOGGER.debug(
                        "Daikin rate-limited a refresh; retaining cached state"
                    )
                    return devices
                raise UpdateFailed(
                    translation_domain=DOMAIN,
                    translation_key="rate_limit_exceeded",
                    retry_after=err.retry_after,
                ) from err
            except OnectaConnectionError as err:
                raise UpdateFailedUnreachable(
                    translation_domain=DOMAIN,
                    translation_key="connection_failed",
                ) from err
            except OnectaAuthenticationError as err:
                # A listing 401 or 403 invalidates account access; a command 403
                # only denies that characteristic and does not justify reauth.
                raise ConfigEntryAuthFailed(
                    translation_domain=DOMAIN,
                    translation_key="authentication_failed",
                ) from err
            except OnectaResponseError as err:
                raise UpdateFailed(
                    translation_domain=DOMAIN,
                    translation_key="invalid_response",
                ) from err
            except OnectaApiError as err:
                raise UpdateFailed(
                    translation_domain=DOMAIN,
                    translation_key="api_error",
                    translation_placeholders={"status": str(err.status)},
                ) from err

            if cloud_devices is None:
                retry_after = self._polling_backoff_remaining() or (
                    self._post_write_cooldown_remaining()
                )
                if retry_after is None:
                    self.update_interval = self._determine_update_interval()
                else:
                    self.update_interval = retry_after
                if retry_after is not None and not self.last_update_success:
                    raise UpdateFailed(
                        translation_domain=DOMAIN,
                        translation_key=(
                            "rate_limit_exceeded"
                            if self._polling_backoff_until is not None
                            else "refresh_deferred"
                        ),
                        retry_after=retry_after.total_seconds(),
                    )
            else:
                self._cancel_post_write_refresh()
                cloud_devices = self._handle_replaced_gateways(
                    cloud_devices, entities_loaded=previous_devices is not None
                )
                cloud_device_ids = {device.id for device in cloud_devices}
                for device_id, device in devices.items():
                    if device_id not in cloud_device_ids:
                        device.mark_unavailable()

                pending_cleanup_ids, migration_pending = self._pending_v5_cleanup_ids(
                    cloud_device_ids
                )

                newly_present_ids: set[str] = set()
                registration_ids: set[str] = set()
                for dev_data in cloud_devices:
                    if dev_data.id in devices:
                        device = devices[dev_data.id]
                        was_present = device.present_in_cloud
                        registry_metadata_changed = (
                            device.set_device_data(dev_data) or not was_present
                        )
                    else:
                        device = DaikinOnectaDevice(dev_data)
                        devices[dev_data.id] = device
                        was_present = False
                        registry_metadata_changed = True
                    if not was_present:
                        newly_present_ids.add(device.id)
                    if registry_metadata_changed and previous_devices is not None:
                        registration_ids.add(device.id)

                self._migrate_ready_gateways(
                    devices,
                    cloud_device_ids,
                    pending_cleanup_ids,
                    newly_present_ids,
                )
                for device_id in registration_ids:
                    self._async_register_device(devices[device_id])

                cleanup_ids = {
                    device_id
                    for device_id in cloud_device_ids & pending_cleanup_ids
                    if devices[device_id].gateway_online
                    and devices[device_id].device.management_points
                    and not is_missing_v5_management_points(
                        self.hass, self.config_entry, devices[device_id]
                    )
                }
                if cleanup_ids:
                    cleanup_devices = {
                        device_id: devices[device_id] for device_id in cleanup_ids
                    }
                    remove_obsolete_v5_entities(
                        self.hass, self.config_entry, cleanup_devices
                    )
                    remove_obsolete_v5_devices(
                        self.hass, self.config_entry, cleanup_devices
                    )
                    pending_cleanup_ids.difference_update(cleanup_ids)
                if migration_pending or cleanup_ids:
                    entry_data = dict(self.config_entry.data)
                    if pending_cleanup_ids:
                        entry_data[PENDING_V5_CLEANUP_GATEWAY_IDS] = sorted(
                            pending_cleanup_ids
                        )
                    else:
                        entry_data.pop(PENDING_V5_CLEANUP_GATEWAY_IDS, None)
                    self.hass.config_entries.async_update_entry(
                        self.config_entry,
                        data=entry_data,
                        minor_version=CONFIG_ENTRY_MINOR_VERSION,
                    )

                self.update_interval = self._determine_update_interval()

        return devices

    def _determine_update_interval(self) -> timedelta:
        """Determine the next polling interval."""
        now = dt_util.now()
        high_interval, low_interval = self._polling_intervals()
        scan_interval = int(low_interval.total_seconds())
        high_scan_interval = int(high_interval.total_seconds())
        hs, ls = self._polling_window_starts()
        in_high_frequency_window = self._in_between(now.time(), hs, ls)
        if in_high_frequency_window:
            scan_interval = high_scan_interval
        else:
            # When switching from high to low frequency polling we need to randomize the first
            # poll so that we spread the load to daikin, so for example when we have a low start at
            # 22:00 and a high scan interval of 9 minutes we randomize the next poll when it is
            # between 22:00 and 22:09
            end_time = (
                dt_util.start_of_local_day()
                + timedelta(
                    hours=ls.hour,
                    minutes=ls.minute,
                    seconds=ls.second + high_scan_interval,
                )
            ).time()
            if high_scan_interval <= scan_interval and self._in_between(
                now.time(), ls, end_time
            ):
                scan_interval = random.randint(high_scan_interval, scan_interval)

        if hs != ls:
            boundary = ls if in_high_frequency_window else hs
            now_utc = dt_util.as_utc(now)
            next_boundary = datetime.combine(
                now.date(), boundary, dt_util.DEFAULT_TIME_ZONE
            ).replace(fold=now.fold)
            if dt_util.as_utc(next_boundary) <= now_utc:
                # During the first occurrence of the daylight-saving rollback
                # hour, the same local boundary can occur once more today.
                repeated_boundary = next_boundary.replace(fold=1)
                if dt_util.as_utc(repeated_boundary) > now_utc:
                    next_boundary = repeated_boundary
                else:
                    next_boundary = datetime.combine(
                        now.date() + timedelta(days=1),
                        boundary,
                        dt_util.DEFAULT_TIME_ZONE,
                    )
            next_boundary_utc = dt_util.as_utc(next_boundary)
            boundary_delay = int((next_boundary_utc - now_utc).total_seconds())
            if self._is_nonexistent_local_time(next_boundary):
                # A local boundary in the spring-forward gap resolves later
                # than the clock transition. Poll at the transition so the
                # next calculation can apply the active window's interval.
                boundary_delay = int(
                    (
                        self._next_clock_transition(
                            now_utc, next_boundary_utc, next_boundary.tzinfo
                        )
                        - now_utc
                    ).total_seconds()
                )
                scan_interval = min(
                    scan_interval, max(high_scan_interval, boundary_delay)
                )
            elif boundary_delay < high_scan_interval:
                # Never schedule a zero-length or excessively short interval.
                scan_interval = high_scan_interval
            else:
                scan_interval = min(scan_interval, boundary_delay)

        return timedelta(seconds=scan_interval)

    def _polling_intervals(self) -> tuple[timedelta, timedelta]:
        """Return polling intervals within the available daily API-call budget."""
        configured_high = self.config_entry.options.get("high_scan_interval")
        configured_low = self.config_entry.options.get("low_scan_interval")
        requested_high = (
            timedelta(minutes=configured_high)
            if configured_high is not None
            else _HIGH_SCAN_INTERVAL
        )
        requested_low = (
            timedelta(minutes=configured_low)
            if configured_low is not None
            else _LOW_SCAN_INTERVAL
        )
        rate_limit = self.client.rate_limit.day_limit
        daily_limit = (
            rate_limit
            if isinstance(rate_limit, int) and rate_limit > 0
            else _DEFAULT_DAILY_CALL_LIMIT
        )
        daily_budget = max(2, int(daily_limit * _POLLING_BUDGET_FRACTION))

        day_seconds = timedelta(days=1).total_seconds()
        high_start, low_start = self._polling_window_starts()
        high_window_seconds = (
            0
            if high_start == low_start
            else (
                datetime.combine(datetime.min, low_start)
                - datetime.combine(datetime.min, high_start)
            ).total_seconds()
            % day_seconds
        )
        low_window_seconds = day_seconds - high_window_seconds
        interval_ratio = requested_low / requested_high
        minimum_interval = int(_MINIMUM_POLL_INTERVAL.total_seconds())
        high_interval = max(
            minimum_interval,
            int(requested_high.total_seconds()),
            ceil(
                (high_window_seconds + low_window_seconds / interval_ratio)
                / daily_budget
            ),
        )
        low_interval = max(
            minimum_interval,
            int(requested_low.total_seconds()),
            ceil(high_interval * interval_ratio),
        )

        while (
            ceil(high_window_seconds / high_interval)
            + ceil(low_window_seconds / low_interval)
            > daily_budget
        ):
            high_interval += 1
            low_interval = max(
                minimum_interval,
                int(requested_low.total_seconds()),
                ceil(high_interval * interval_ratio),
            )

        result = timedelta(seconds=high_interval), timedelta(seconds=low_interval)
        budget_adjustment = (
            requested_high,
            requested_low,
            result[0],
            result[1],
            daily_budget,
        )
        if result[0] > requested_high or result[1] > requested_low:
            if budget_adjustment != self._last_budget_adjustment:
                _LOGGER.info(
                    "Increasing Daikin polling intervals from %s/%s to %s/%s "
                    "to keep scheduled polling within %s calls per day",
                    requested_high,
                    requested_low,
                    result[0],
                    result[1],
                    daily_budget,
                )
            self._last_budget_adjustment = budget_adjustment
        else:
            self._last_budget_adjustment = None
        return result

    def _polling_window_starts(self) -> tuple[time, time]:
        """Return the configured high- and low-frequency window starts."""
        high_scan_start = self.config_entry.options.get("high_scan_start")
        low_scan_start = self.config_entry.options.get("low_scan_start")
        high_start = (
            dt_util.parse_time(high_scan_start)
            if isinstance(high_scan_start, str)
            else None
        ) or _HIGH_SCAN_START
        low_start = (
            dt_util.parse_time(low_scan_start)
            if isinstance(low_scan_start, str)
            else None
        ) or _LOW_SCAN_START
        return high_start, low_start

    @staticmethod
    def _in_between(now: time, start: time, end: time) -> bool:
        """Return whether now is between start and end, including overnight ranges."""
        if start <= end:
            return start <= now < end
        return start <= now or now < end

    @staticmethod
    def _is_nonexistent_local_time(value: datetime) -> bool:
        """Return whether an aware datetime falls within a clock-forward gap."""
        if value.tzinfo is None:
            raise ValueError("Local time must be timezone-aware")
        return dt_util.as_utc(value).astimezone(value.tzinfo).replace(
            tzinfo=None
        ) != value.replace(tzinfo=None)

    @staticmethod
    def _next_clock_transition(
        start: datetime, end: datetime, timezone: tzinfo | None
    ) -> datetime:
        """Return the first UTC offset transition between two UTC datetimes."""
        if timezone is None:
            raise ValueError("Timezone is required to find a clock transition")
        offset = start.astimezone(timezone).utcoffset()
        if end.astimezone(timezone).utcoffset() == offset:
            raise ValueError("Datetimes do not span a clock transition")

        while end - start > timedelta(seconds=1):
            midpoint = start + (end - start) / 2
            if midpoint.astimezone(timezone).utcoffset() == offset:
                start = midpoint
            else:
                end = midpoint
        return end
