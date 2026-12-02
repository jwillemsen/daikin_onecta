"""Tests for Daikin Onecta diagnostics."""

from hashlib import sha256
from types import MappingProxyType
from unittest.mock import MagicMock, patch

from daikin_onecta import OnectaConnectionError, Site
from homeassistant.components.diagnostics import REDACTED
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    OAuth2TokenRequestConnectionError,
    OAuth2TokenRequestError,
    OAuth2TokenRequestReauthError,
)
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.discovery_flow import DiscoveryKey
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.diagnostics import (
    get_diagnostics_for_config_entry,
    get_diagnostics_for_device,
)
from pytest_homeassistant.typing import ClientSessionGenerator
from syrupy.assertion import SnapshotAssertion
from syrupy.filters import props

from .conftest import DOMAIN, MockOnectaClient
from .platform_helpers import _async_setup_fixture


async def test_diagnostics(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    config_entry: MockConfigEntry,
    snapshot: SnapshotAssertion,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Test cached cloud data is provided with identifying data redacted."""
    await _async_setup_fixture(hass, config_entry, "minimal_data")
    hass.config_entries.async_update_entry(
        config_entry,
        title="Private account name",
        discovery_keys=MappingProxyType(
            {
                "_https._tcp.local.": (
                    DiscoveryKey(
                        domain="_https._tcp.local.",
                        key="altherma4-private-serial._https._tcp.local.",
                        version=1,
                    ),
                ),
            }
        ),
    )
    coordinator = config_entry.runtime_data
    gateway_id = next(iter(coordinator.data))
    hass.config_entries.async_update_entry(
        config_entry,
        data={
            **config_entry.data,
            "pending_v5_cleanup_gateway_ids": [gateway_id],
        },
    )
    mock_onecta_client.get_gateway_devices.reset_mock()
    mock_onecta_client.get_sites.return_value = [
        Site(
            id="site-1",
            name="Home",
            gateway_device_ids=[
                device.id for device in (config_entry.runtime_data.data or {}).values()
            ],
        )
    ]

    with patch(
        "custom_components.daikin_onecta.diagnostics.secrets.token_bytes",
        side_effect=[b"first diagnostic salt", b"second diagnostic salt"],
    ):
        diagnostics = await get_diagnostics_for_config_entry(
            hass, hass_client, config_entry
        )
        second_diagnostics = await get_diagnostics_for_config_entry(
            hass, hass_client, config_entry
        )

    assert diagnostics["config_entry"]["data"]["token"] == REDACTED
    assert (
        diagnostics["config_entry"]["data"]["pending_v5_cleanup_gateway_ids"]
        == REDACTED
    )
    assert diagnostics == snapshot(
        exclude=props("entry_id", "created_at", "modified_at")
    )
    assert diagnostics["config_entry"]["title"] == REDACTED
    assert diagnostics["config_entry"]["discovery_keys"] == REDACTED
    assert diagnostics["devices"]
    assert diagnostics["devices"][0]["id"] == REDACTED
    gateway = next(
        point
        for point in diagnostics["devices"][0]["management_points"]
        if point["management_point_type"] == "gateway"
    )
    assert gateway["characteristics"]["ipAddress"] == REDACTED
    assert diagnostics["sites"]["data"][0]["id"] == REDACTED
    assert diagnostics["sites"]["data"][0]["name"] == REDACTED
    assert diagnostics["sites"]["gateway_membership"][0] == {
        "gateway_id_hash": sha256(
            b"first diagnostic salt" + gateway_id.encode()
        ).hexdigest()[:8],
        "linked_to_site": True,
    }
    assert (
        diagnostics["sites"]["gateway_membership"][0]["gateway_id_hash"]
        != second_diagnostics["sites"]["gateway_membership"][0]["gateway_id_hash"]
    )
    assert gateway_id not in repr(diagnostics["sites"])
    assert gateway_id not in repr(diagnostics["config_entry"])
    mock_onecta_client.get_sites.assert_awaited_once_with()
    mock_onecta_client.get_gateway_devices.assert_not_awaited()


async def test_diagnostics_redacts_gateway_ssids(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    config_entry: MockConfigEntry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Redact gateway Wi-Fi names from cached cloud data."""
    await _async_setup_fixture(hass, config_entry, "climate_floorheatingairflow")
    mock_onecta_client.get_gateway_devices.reset_mock()
    mock_onecta_client.get_sites.return_value = []

    diagnostics = await get_diagnostics_for_config_entry(
        hass, hass_client, config_entry
    )

    gateways = [
        point
        for device in diagnostics["devices"]
        for point in device["management_points"]
        if point["management_point_type"] == "gateway"
    ]
    assert gateways
    for gateway in gateways:
        characteristics = gateway["characteristics"]
        assert characteristics["ssid"] == REDACTED
        assert characteristics["wifiConnectionSSID"] == REDACTED


async def test_diagnostics_redacts_entity_names_and_ip_state(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Use anonymous keys and redact identifying entity state and names."""
    await _async_setup_fixture(hass, config_entry, "minimal_data")
    entity = entity_registry.async_get_or_create(
        "sensor",
        DOMAIN,
        "private-ip-unique-id",
        config_entry=config_entry,
        suggested_object_id="private_bedroom_ip",
        translation_key="ipaddress",
    )
    hass.states.async_set(
        entity.entity_id,
        "192.0.2.123",
        {"friendly_name": "Private bedroom IP address"},
    )
    mock_onecta_client.get_sites.return_value = []

    diagnostics = await get_diagnostics_for_config_entry(
        hass, hass_client, config_entry
    )

    assert all(key.startswith("entity_") for key in diagnostics["entities"])
    ip_entity = next(
        entity_info
        for entity_info in diagnostics["entities"].values()
        if entity_info["translation_key"] == "ipaddress" and "state" in entity_info
    )
    assert ip_entity["state"] == REDACTED
    assert "entity_id" not in ip_entity
    assert "original_name" not in ip_entity
    assert "friendly_name" not in ip_entity["attributes"]
    assert "private_bedroom" not in repr(diagnostics["entities"])


async def test_device_diagnostics(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Provide diagnostics for a gateway device and its registered entities."""
    await _async_setup_fixture(hass, config_entry, "minimal_data")
    coordinator = config_entry.runtime_data
    gateway_id = next(iter(coordinator.data))
    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, gateway_id), config_entry.entry_id
    )
    assert device is not None

    diagnostics = await get_diagnostics_for_device(
        hass, hass_client, config_entry, device
    )

    assert diagnostics["device"]["id"] == REDACTED
    assert diagnostics["coordinator"]["last_update_success"] is True
    assert diagnostics["entities"]
    expected_entities = [
        entry
        for entry in er.async_entries_for_device(
            entity_registry, device.id, include_disabled_entities=True
        )
        if entry.config_entry_id == config_entry.entry_id
    ]
    assert len(diagnostics["entities"]) == len(expected_entities)
    assert all(
        entity["unique_id"] == REDACTED for entity in diagnostics["entities"].values()
    )


async def test_child_device_diagnostics_resolve_gateway(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Resolve a physical management-point device to its owning gateway."""
    await _async_setup_fixture(hass, config_entry, "dry")
    coordinator = config_entry.runtime_data
    gateway_id = next(iter(coordinator.data))
    child_device = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"{gateway_id}_indoorUnit"), config_entry.entry_id
    )
    assert child_device is not None

    diagnostics = await get_diagnostics_for_device(
        hass, hass_client, config_entry, child_device
    )

    assert diagnostics["device"]["id"] == REDACTED
    assert diagnostics["device"]["device_model"] == "dx4"


async def test_diagnostics_redacts_serialized_product_identifiers(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    config_entry: MockConfigEntry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Redact the serialized identifier of an Altherma management point."""
    await _async_setup_fixture(hass, config_entry, "altherma_firmwareupdate")
    mock_onecta_client.get_sites.return_value = []

    diagnostics = await get_diagnostics_for_config_entry(
        hass, hass_client, config_entry
    )

    point = next(
        point
        for device in diagnostics["devices"]
        for point in device["management_points"]
        if "sgtin" in point["characteristics"]
    )
    assert point["characteristics"]["sgtin"] == REDACTED


@pytest.mark.parametrize(
    "error",
    [
        OnectaConnectionError(
            "private network details", method="GET", path="/v1/sites"
        ),
        OAuth2TokenRequestReauthError(
            domain="daikin_onecta",
            request_info=MagicMock(),
            status=401,
            message="private token details",
        ),
        OAuth2TokenRequestConnectionError(domain="daikin_onecta"),
        TimeoutError("private timeout details"),
    ],
)
async def test_diagnostics_reports_site_lookup_failures(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    config_entry: MockConfigEntry,
    error: Exception,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Keep diagnostics available when the explicit Sites lookup fails."""
    await _async_setup_fixture(hass, config_entry, "minimal_data")
    mock_onecta_client.get_sites.side_effect = error

    diagnostics = await get_diagnostics_for_config_entry(
        hass, hass_client, config_entry
    )

    assert diagnostics["sites"]["error"] == {
        "type": type(error).__name__,
        "status": getattr(error, "status", None),
    }
    assert diagnostics["devices"]
    assert "private" not in str(diagnostics)


async def test_diagnostics_reports_oauth_token_failure(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    config_entry: MockConfigEntry,
    snapshot: SnapshotAssertion,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Include OAuth token refresh failures in diagnostics instead of returning 500."""
    await _async_setup_fixture(hass, config_entry, "minimal_data")
    mock_onecta_client.get_sites.side_effect = OAuth2TokenRequestError(
        domain="daikin_onecta",
        request_info=MagicMock(),
        status=401,
        message="private token details",
    )

    diagnostics = await get_diagnostics_for_config_entry(
        hass, hass_client, config_entry
    )

    assert diagnostics["sites"] == snapshot
    assert diagnostics["sites"] == {
        "error": {"type": "OAuth2TokenRequestError", "status": 401}
    }
