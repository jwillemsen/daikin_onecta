"""Tests for the schedule data actions on every entity that carries a schedule."""

from copy import deepcopy
import json
from typing import Any

from daikin_onecta.exceptions import OnectaConnectionError
from daikin_onecta.models import GatewayDevice, ManagementPoint
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.target import TargetKey
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.daikin_onecta.const import DOMAIN
from custom_components.daikin_onecta.entity import DaikinScheduleEntity
from custom_components.daikin_onecta.services import (
    OnectaService,
    OnectaServiceArgument,
    _schedule_entities,
)

from .conftest import MockOnectaClient
from .platform_helpers import _FIXTURE_PATH, _async_setup_fixture

ALL_FIXTURES = sorted(
    path.stem
    for path in _FIXTURE_PATH.glob("*.json")
    if isinstance(json.loads(path.read_text()), list)
)


def _load_gateway_devices(*fixtures: str) -> list[GatewayDevice]:
    """Load and combine the gateway devices of archived cloud responses."""
    return [
        GatewayDevice.from_dict(device)
        for fixture in fixtures
        for device in json.loads((_FIXTURE_PATH / f"{fixture}.json").read_text())
    ]


async def _async_setup(
    hass: HomeAssistant, config_entry: MockConfigEntry, *fixtures: str
) -> None:
    """Set up the integration with the devices of one or more fixtures."""
    await _async_setup_fixture(
        hass,
        config_entry,
        fixtures[0],
        gateway_devices=_load_gateway_devices(*fixtures),
    )


def _schedule_entity(
    hass: HomeAssistant, domain: str, point_type: str
) -> tuple[DaikinScheduleEntity, ManagementPoint]:
    """Return the first schedule entity of a domain for a management point type."""
    for entity in _schedule_entities(hass).values():
        assert isinstance(entity, DaikinScheduleEntity)
        point = entity._management_point
        if (
            entity.entity_id.startswith(f"{domain}.")
            and point is not None
            and point.management_point_type == point_type
            and point.schedule is not None
        ):
            return entity, point
    raise AssertionError(f"No {domain} schedule entity for {point_type}")


def _schedules(point: ManagementPoint, mode: str) -> dict[str, Any]:
    """Return an editable copy of all schedules of one mode."""
    assert point.schedule is not None
    return deepcopy(point.schedule.value.modes[mode].raw_schedules)


async def _async_set_schedule_data(
    hass: HomeAssistant, entity_ids: list[str], schedules: dict[str, Any]
) -> None:
    """Call the set schedule data action."""
    await hass.services.async_call(
        DOMAIN,
        OnectaService.SET_SCHEDULE_DATA,
        {TargetKey.ENTITY_ID: entity_ids, OnectaServiceArgument.SCHEDULES: schedules},
        blocking=True,
    )


@pytest.mark.parametrize("fixture", ALL_FIXTURES)
async def test_every_schedule_has_an_entity(
    hass: HomeAssistant, config_entry: MockConfigEntry, fixture: str
) -> None:
    """Expose the schedule of every management point that has one."""
    await _async_setup(hass, config_entry, fixture)
    coordinator = config_entry.runtime_data
    assert coordinator.data is not None
    points_with_schedule = {
        (gateway_id, point.embedded_id)
        for gateway_id, device in coordinator.data.items()
        for point in device.device.management_points
        if point.schedule is not None
    }

    exposed = {
        entity.management_point_identity
        for entity in _schedule_entities(hass).values()
        if isinstance(entity, DaikinScheduleEntity)
        and (point := entity._management_point) is not None
        and point.schedule is not None
    }

    assert exposed == points_with_schedule


@pytest.mark.parametrize(
    ("fixture", "domain", "point_type"),
    [
        ("altherma_schedule", Platform.WATER_HEATER, "domesticHotWaterTank"),
        ("mc80z", Platform.WATER_HEATER, "domesticHotWaterTank"),
        ("mc80z", Platform.FAN, "climateControl"),
    ],
)
async def test_get_schedule_data_on_tank_and_air_purifier(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fixture: str,
    domain: str,
    point_type: str,
) -> None:
    """Return the schedules of a hot water tank and of an air purifier."""
    await _async_setup(hass, config_entry, fixture)
    entity, point = _schedule_entity(hass, domain, point_type)
    assert point.schedule is not None

    response = await hass.services.async_call(
        DOMAIN,
        OnectaService.GET_SCHEDULE_DATA,
        {TargetKey.ENTITY_ID: entity.entity_id},
        blocking=True,
        return_response=True,
    )

    assert response == {
        entity.entity_id: {
            OnectaServiceArgument.SCHEDULES: {
                mode: mode_data.raw_schedules
                for mode, mode_data in point.schedule.value.modes.items()
            }
        }
    }


async def test_get_schedule_data_on_mixed_targets(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Return the schedules of a climate zone and a tank grouped per entity."""
    await _async_setup(hass, config_entry, "altherma_schedule")
    climate, _ = _schedule_entity(hass, Platform.CLIMATE, "climateControl")
    tank, _ = _schedule_entity(hass, Platform.WATER_HEATER, "domesticHotWaterTank")

    response = await hass.services.async_call(
        DOMAIN,
        OnectaService.GET_SCHEDULE_DATA,
        {TargetKey.ENTITY_ID: [climate.entity_id, tank.entity_id]},
        blocking=True,
        return_response=True,
    )

    assert response is not None
    assert set(response) == {climate.entity_id, tank.entity_id}


@pytest.mark.parametrize(
    ("fixture", "domain", "point_type", "mode", "action"),
    [
        (
            "mc80z",
            Platform.WATER_HEATER,
            "domesticHotWaterTank",
            "heating",
            {"domesticHotWaterTemperature": 50},
        ),
        (
            "mc80z",
            Platform.FAN,
            "climateControl",
            "any",
            {"fanSpeed": {"currentMode": "auto"}, "airPurificationMode": "auto"},
        ),
    ],
)
async def test_set_schedule_data_on_tank_and_air_purifier(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_onecta_client: MockOnectaClient,
    fixture: str,
    domain: str,
    point_type: str,
    mode: str,
    action: dict[str, Any],
) -> None:
    """Replace the schedules of a hot water tank and of an air purifier."""
    await _async_setup(hass, config_entry, fixture)
    entity, point = _schedule_entity(hass, domain, point_type)
    schedules = _schedules(point, mode)
    first_id = next(iter(schedules))
    schedules[first_id]["actions"] = {"monday": {"07:00:00": action}}

    await _async_set_schedule_data(hass, [entity.entity_id], {mode: schedules})

    mock_onecta_client.put_management_point.assert_awaited_once_with(
        entity.management_point_identity[0],
        point.embedded_id,
        f"schedule/{mode}/schedules",
        schedules,
    )
    assert entity.get_schedule_data()[mode] == schedules


async def test_set_schedule_data_rejects_action_from_another_device(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Refuse an air conditioner schedule for an air purifier with the same IDs."""
    # Both use the "any" mode with schedules "0" to "2", so only the action
    # types tell the two apart. Nothing is written to either device.
    await _async_setup(hass, config_entry, "climate_floorheatingairflow", "mc80z")
    climate, climate_point = _schedule_entity(hass, Platform.CLIMATE, "climateControl")
    purifier, purifier_point = _schedule_entity(hass, Platform.FAN, "climateControl")
    schedules = _schedules(climate_point, "any")
    assert set(schedules) == set(_schedules(purifier_point, "any"))
    schedules["0"]["actions"] = {
        "monday": {"07:00:00": {"operationMode": "heating", "roomTemperature": 21}}
    }

    with pytest.raises(ServiceValidationError) as err:
        await _async_set_schedule_data(
            hass, [climate.entity_id, purifier.entity_id], {"any": schedules}
        )

    assert err.value.translation_key == "schedule_action_unsupported"
    assert err.value.translation_placeholders is not None
    assert err.value.translation_placeholders["action"] == "operationMode"
    mock_onecta_client.put_management_point.assert_not_awaited()


async def test_set_schedule_data_validates_every_target_before_writing(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Write nothing when a later target rejects the schedule data."""
    await _async_setup(hass, config_entry, "mc80z")
    purifier, point = _schedule_entity(hass, Platform.FAN, "climateControl")
    tank, _ = _schedule_entity(hass, Platform.WATER_HEATER, "domesticHotWaterTank")

    with pytest.raises(ServiceValidationError) as err:
        await _async_set_schedule_data(
            hass,
            [purifier.entity_id, tank.entity_id],
            {"any": _schedules(point, "any")},
        )

    assert err.value.translation_key == "schedule_data_invalid"
    mock_onecta_client.put_management_point.assert_not_awaited()


async def test_set_schedule_data_requires_every_schedule_of_a_mode(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Refuse a partial mode, which Daikin would treat as deleting schedules."""
    await _async_setup(hass, config_entry, "mc80z")
    purifier, point = _schedule_entity(hass, Platform.FAN, "climateControl")
    schedules = _schedules(point, "any")
    assert len(schedules) > 1
    del schedules[next(iter(schedules))]

    with pytest.raises(ServiceValidationError) as err:
        await _async_set_schedule_data(hass, [purifier.entity_id], {"any": schedules})

    assert err.value.translation_key == "schedule_data_incomplete"
    mock_onecta_client.put_management_point.assert_not_awaited()


@pytest.mark.parametrize(
    "actions",
    [
        "invalid",
        {"monday": "invalid"},
        {"monday": {"07:00:00": "invalid"}},
    ],
)
async def test_set_schedule_data_rejects_malformed_actions(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_onecta_client: MockOnectaClient,
    actions: Any,
) -> None:
    """Refuse actions that do not follow the day, time and action structure."""
    await _async_setup(hass, config_entry, "mc80z")
    tank, point = _schedule_entity(hass, Platform.WATER_HEATER, "domesticHotWaterTank")
    schedules = _schedules(point, "heating")
    schedules["0"]["actions"] = actions

    with pytest.raises(ServiceValidationError) as err:
        await _async_set_schedule_data(hass, [tank.entity_id], {"heating": schedules})

    assert err.value.translation_key == "schedule_data_invalid"
    mock_onecta_client.put_management_point.assert_not_awaited()


async def test_set_schedule_data_accepts_any_action_without_action_types(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Leave action types to Daikin when the cloud does not report them."""
    await _async_setup(hass, config_entry, "mc80z")
    tank, point = _schedule_entity(hass, Platform.WATER_HEATER, "domesticHotWaterTank")
    assert point.schedule is not None
    point.schedule.value.modes["heating"].action_types = None
    schedules = _schedules(point, "heating")
    schedules["0"]["actions"] = {"monday": {"07:00:00": {"newActionType": 1}}}

    await _async_set_schedule_data(hass, [tank.entity_id], {"heating": schedules})

    mock_onecta_client.put_management_point.assert_awaited_once()


async def test_set_schedule_data_reports_failed_write(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Report a failed tank schedule write and keep the cached schedules."""
    await _async_setup(hass, config_entry, "mc80z")
    tank, point = _schedule_entity(hass, Platform.WATER_HEATER, "domesticHotWaterTank")
    original = _schedules(point, "heating")
    schedules = deepcopy(original)
    schedules["0"]["actions"] = {
        "monday": {"07:00:00": {"domesticHotWaterTemperature": 50}}
    }
    mock_onecta_client.put_management_point.side_effect = OnectaConnectionError(
        "test connection failure", method="PUT", path="/test"
    )

    with pytest.raises(Exception) as err:
        await _async_set_schedule_data(hass, [tank.entity_id], {"heating": schedules})

    assert getattr(err.value, "translation_key", None) == "schedule_data_update_failed"
    assert _schedules(point, "heating") == original


async def test_get_schedule_data_rejects_tank_without_schedule(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Report a tank without a schedule instead of returning empty data."""
    await _async_setup(hass, config_entry, "altherma")
    tanks = [
        entity
        for entity in _schedule_entities(hass).values()
        if entity.entity_id.startswith(f"{Platform.WATER_HEATER}.")
    ]
    assert tanks
    tank = tanks[0]
    assert isinstance(tank, DaikinScheduleEntity)
    point = tank._management_point
    assert point is not None
    assert point.schedule is None

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN,
            OnectaService.GET_SCHEDULE_DATA,
            {TargetKey.ENTITY_ID: tank.entity_id},
            blocking=True,
            return_response=True,
        )

    assert err.value.translation_key == "schedule_data_unavailable"
    with pytest.raises(ServiceValidationError) as err:
        tank.get_schedule_data()
    assert err.value.translation_key == "schedule_data_unavailable"


async def test_set_schedule_data_rejects_read_only_schedule_characteristic(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Refuse writes when Daikin reports the whole schedule as not settable."""
    await _async_setup(hass, config_entry, "holidaymode")
    climate, point = _schedule_entity(hass, Platform.CLIMATE, "climateControl")
    assert point.schedule is not None
    assert not point.schedule.settable

    with pytest.raises(ServiceValidationError) as err:
        await _async_set_schedule_data(
            hass, [climate.entity_id], {"heating": _schedules(point, "heating")}
        )

    assert err.value.translation_key == "schedule_data_unavailable"
    mock_onecta_client.put_management_point.assert_not_awaited()


async def _async_put_in_area(
    hass: HomeAssistant, entity_ids: list[str], area_name: str
) -> str:
    """Assign the devices of entities to a new area and return its ID."""
    area = ar.async_get(hass).async_create(area_name)
    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    for entity_id in entity_ids:
        entry = entity_registry.async_get(entity_id)
        assert entry is not None
        assert entry.device_id is not None
        device_registry.async_update_device(entry.device_id, area_id=area.id)
    return area.id


async def test_area_target_skips_entities_without_schedule(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Read and write the scheduled zone of an area that also holds a plain tank."""
    await _async_setup(hass, config_entry, "altherma")
    climate, point = _schedule_entity(hass, Platform.CLIMATE, "climateControl")
    tank = next(
        entity
        for entity_id, entity in _schedule_entities(hass).items()
        if entity_id.startswith(f"{Platform.WATER_HEATER}.")
    )
    assert isinstance(tank, DaikinScheduleEntity)
    assert not tank.has_schedule
    area_id = await _async_put_in_area(
        hass, [climate.entity_id, tank.entity_id], "Utility room"
    )

    response = await hass.services.async_call(
        DOMAIN,
        OnectaService.GET_SCHEDULE_DATA,
        {TargetKey.AREA_ID: area_id},
        blocking=True,
        return_response=True,
    )
    assert response is not None
    assert list(response) == [climate.entity_id]

    schedules = _schedules(point, "heating")
    await hass.services.async_call(
        DOMAIN,
        OnectaService.SET_SCHEDULE_DATA,
        {
            TargetKey.AREA_ID: area_id,
            OnectaServiceArgument.SCHEDULES: {"heating": schedules},
        },
        blocking=True,
    )
    mock_onecta_client.put_management_point.assert_awaited_once_with(
        climate.management_point_identity[0],
        point.embedded_id,
        "schedule/heating/schedules",
        schedules,
    )


async def test_area_target_without_any_schedule_is_reported(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Report an area whose only schedule entity has no schedule."""
    await _async_setup(hass, config_entry, "altherma")
    tank = next(
        entity
        for entity_id, entity in _schedule_entities(hass).items()
        if entity_id.startswith(f"{Platform.WATER_HEATER}.")
    )
    area_id = await _async_put_in_area(hass, [tank.entity_id], "Garage")

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN,
            OnectaService.GET_SCHEDULE_DATA,
            {TargetKey.AREA_ID: area_id},
            blocking=True,
            return_response=True,
        )

    assert err.value.translation_key == "schedule_data_unavailable"


async def test_explicit_target_without_schedule_is_rejected(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Refuse a named tank without a schedule instead of writing only the zone."""
    await _async_setup(hass, config_entry, "altherma")
    climate, point = _schedule_entity(hass, Platform.CLIMATE, "climateControl")
    tank = next(
        entity
        for entity_id, entity in _schedule_entities(hass).items()
        if entity_id.startswith(f"{Platform.WATER_HEATER}.")
    )
    assert isinstance(tank, DaikinScheduleEntity)
    assert not tank.has_schedule
    entity_ids = [climate.entity_id, tank.entity_id]

    with pytest.raises(ServiceValidationError) as err:
        await _async_set_schedule_data(
            hass, entity_ids, {"heating": _schedules(point, "heating")}
        )
    assert err.value.translation_key == "schedule_data_unavailable"
    mock_onecta_client.put_management_point.assert_not_awaited()

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN,
            OnectaService.GET_SCHEDULE_DATA,
            {TargetKey.ENTITY_ID: entity_ids},
            blocking=True,
            return_response=True,
        )
    assert err.value.translation_key == "schedule_data_unavailable"


async def test_group_target_skips_entities_without_schedule(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Treat a group like an area: write only its member that has a schedule."""
    await _async_setup(hass, config_entry, "altherma")
    climate, point = _schedule_entity(hass, Platform.CLIMATE, "climateControl")
    tank = next(
        entity
        for entity_id, entity in _schedule_entities(hass).items()
        if entity_id.startswith(f"{Platform.WATER_HEATER}.")
    )
    assert isinstance(tank, DaikinScheduleEntity)
    assert not tank.has_schedule
    assert await async_setup_component(
        hass,
        "group",
        {"group": {"utility_room": {"entities": [climate.entity_id, tank.entity_id]}}},
    )
    await hass.async_block_till_done()
    schedules = _schedules(point, "heating")

    await _async_set_schedule_data(hass, ["group.utility_room"], {"heating": schedules})

    mock_onecta_client.put_management_point.assert_awaited_once_with(
        climate.management_point_identity[0],
        point.embedded_id,
        "schedule/heating/schedules",
        schedules,
    )


async def test_set_schedule_data_requires_actions_in_every_mode(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Refuse a schedule without actions, even in a later mode, before any write."""
    await _async_setup(hass, config_entry, "altherma")
    climate, point = _schedule_entity(hass, Platform.CLIMATE, "climateControl")
    heating = _schedules(point, "heating")
    cooling = _schedules(point, "cooling")
    del cooling[next(iter(cooling))]["actions"]

    with pytest.raises(ServiceValidationError) as err:
        await _async_set_schedule_data(
            hass, [climate.entity_id], {"heating": heating, "cooling": cooling}
        )

    assert err.value.translation_key == "schedule_data_invalid"
    mock_onecta_client.put_management_point.assert_not_awaited()


async def test_set_schedule_data_accepts_empty_actions(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Accept an empty actions mapping, Daikin's form for an empty schedule."""
    await _async_setup(hass, config_entry, "altherma")
    climate, point = _schedule_entity(hass, Platform.CLIMATE, "climateControl")
    cooling = _schedules(point, "cooling")
    cooling[next(iter(cooling))]["actions"] = {}

    await _async_set_schedule_data(hass, [climate.entity_id], {"cooling": cooling})

    mock_onecta_client.put_management_point.assert_awaited_once()


async def test_schedule_select_follows_renamed_schedule(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_onecta_client: MockOnectaClient,
) -> None:
    """Show a renamed schedule in the schedule select right after the write."""
    await _async_setup(hass, config_entry, "schedule")
    entity_registry = er.async_get(hass)
    select_entry = entity_registry.async_get("select.master_schedule")
    assert select_entry is not None
    state = hass.states.get("select.master_schedule")
    assert state is not None
    assert state.attributes["options"] == ["0", "1", "2", "off"]
    climate = next(
        entity
        for entity_id, entity in _schedule_entities(hass).items()
        if entity_id.startswith(f"{Platform.CLIMATE}.")
        and (entry := entity_registry.async_get(entity_id)) is not None
        and entry.device_id == select_entry.device_id
    )
    assert isinstance(climate, DaikinScheduleEntity)
    point = climate._management_point
    assert point is not None
    schedules = _schedules(point, "any")
    schedules["0"]["name"] = {"value": "Review rename", "settable": True}

    await _async_set_schedule_data(hass, [climate.entity_id], {"any": schedules})

    mock_onecta_client.put_management_point.assert_awaited_once()
    state = hass.states.get("select.master_schedule")
    assert state is not None
    assert state.attributes["options"] == ["Review rename", "1", "2", "off"]
