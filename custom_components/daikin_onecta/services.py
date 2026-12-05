"""Services for Daikin Onecta."""

from collections.abc import Callable, Coroutine
from datetime import date
from enum import StrEnum
from functools import partial
from typing import Any, cast

from homeassistant.components.climate import DOMAIN as CLIMATE_DOMAIN
from homeassistant.components.water_heater import DOMAIN as WATER_HEATER_DOMAIN
from homeassistant.core import (
    EntityServiceResponse,
    HassJobType,
    HomeAssistant,
    ServiceCall,
    SupportsResponse,
    callback,
)
from homeassistant.helpers import config_validation as cv, service
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import DATA_DOMAIN_PLATFORM_ENTITIES
from homeassistant.util.json import JsonObjectType
import probatio

from .climate import DaikinClimate
from .const import DOMAIN
from .entity import DaikinManagementPointEntity, DaikinScheduleDataEntity

# Entity domains whose Daikin management points carry a schedule.
SCHEDULE_ENTITY_DOMAINS = (CLIMATE_DOMAIN, WATER_HEATER_DOMAIN)


class OnectaService(StrEnum):
    """Store keys for Daikin Onecta services."""

    GET_SCHEDULE_DATA = "get_schedule_data"
    SET_HOLIDAY_PERIOD = "set_holiday_period"
    SET_OPERATION_MODE = "set_operation_mode"
    SET_SCHEDULE_DATA = "set_schedule_data"


class OnectaServiceArgument(StrEnum):
    """Store keys for Daikin Onecta service arguments."""

    END_DATE = "end_date"
    OPERATION_MODE = "operation_mode"
    SCHEDULES = "schedules"
    START_DATE = "start_date"


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the Daikin Onecta actions."""

    async def async_set_holiday_period(
        entities: list[DaikinClimate], service_call: ServiceCall
    ) -> None:
        """Set a custom holiday period for each targeted climate zone."""
        start_date: date = service_call.data[OnectaServiceArgument.START_DATE]
        end_date: date = service_call.data[OnectaServiceArgument.END_DATE]
        climate_entities = _entities_by_management_point(entities)

        # Validate every zone before issuing any cloud writes.
        for entity in climate_entities.values():
            entity.validate_holiday_period(start_date, end_date)
        for entity in climate_entities.values():
            await entity.async_set_holiday_period(start_date, end_date)

    service.async_register_batched_platform_entity_service(
        hass,
        DOMAIN,
        OnectaService.SET_HOLIDAY_PERIOD,
        entity_domain=CLIMATE_DOMAIN,
        func=async_set_holiday_period,
        schema={
            probatio.Required(OnectaServiceArgument.START_DATE): cv.date,
            probatio.Required(OnectaServiceArgument.END_DATE): cv.date,
        },
    )

    async def async_set_operation_mode(
        entities: list[DaikinClimate], service_call: ServiceCall
    ) -> None:
        """Set the operation mode of each targeted zone, keeping its power state."""
        operation_mode: str = service_call.data[OnectaServiceArgument.OPERATION_MODE]
        climate_entities = _entities_by_management_point(entities)

        # Validate every zone before issuing any cloud writes.
        for entity in climate_entities.values():
            entity.validate_operation_mode(operation_mode)
        for entity in climate_entities.values():
            await entity.async_set_operation_mode(operation_mode)

    service.async_register_batched_platform_entity_service(
        hass,
        DOMAIN,
        OnectaService.SET_OPERATION_MODE,
        entity_domain=CLIMATE_DOMAIN,
        func=async_set_operation_mode,
        schema={probatio.Required(OnectaServiceArgument.OPERATION_MODE): cv.string},
    )

    async def async_get_schedule_data(
        entities: list[DaikinScheduleDataEntity], _service_call: ServiceCall
    ) -> EntityServiceResponse:
        """Return editable raw schedule definitions for each selected point."""
        schedule_entities = _entities_by_management_point(entities)
        return {
            entity.entity_id: cast(
                JsonObjectType,
                {OnectaServiceArgument.SCHEDULES: entity.get_schedule_data()},
            )
            for entity in schedule_entities.values()
            if entity.entity_id is not None
        }

    _async_register_schedule_service(
        hass,
        OnectaService.GET_SCHEDULE_DATA,
        func=async_get_schedule_data,
        schema={},
        supports_response=SupportsResponse.ONLY,
    )

    async def async_set_schedule_data(
        entities: list[DaikinScheduleDataEntity], service_call: ServiceCall
    ) -> None:
        """Replace the schedules on each selected point with supplied raw data."""
        schedule_data: dict[str, Any] = service_call.data[
            OnectaServiceArgument.SCHEDULES
        ]
        schedule_entities = _entities_by_management_point(entities)
        for entity in schedule_entities.values():
            entity.validate_schedule_data(schedule_data)
        for entity in schedule_entities.values():
            await entity.async_set_schedule_data(schedule_data)

    _async_register_schedule_service(
        hass,
        OnectaService.SET_SCHEDULE_DATA,
        func=async_set_schedule_data,
        schema={probatio.Required(OnectaServiceArgument.SCHEDULES): dict},
    )


@callback
def _async_register_schedule_service(
    hass: HomeAssistant,
    service_name: str,
    *,
    func: Callable[
        [list[DaikinScheduleDataEntity], ServiceCall],
        Coroutine[Any, Any, EntityServiceResponse | None],
    ],
    schema: dict[Any, Any],
    supports_response: SupportsResponse = SupportsResponse.NONE,
) -> None:
    """Register a batched action that targets every schedule entity domain.

    Home Assistant's batched platform helper accepts a single entity domain,
    while schedules exist on climate zones and on domestic hot water tanks.
    """
    hass.services.async_register(
        DOMAIN,
        service_name,
        partial(
            service.batched_entity_service_call,
            hass,
            partial(_schedule_entities, hass),
            func,  # type: ignore[arg-type]
        ),
        cv.make_entity_service_schema(schema),
        supports_response,
        job_type=HassJobType.Coroutinefunction,
    )


@callback
def _schedule_entities(hass: HomeAssistant) -> dict[str, Entity]:
    """Return this integration's entities that expose schedule data."""
    platform_entities = hass.data.get(DATA_DOMAIN_PLATFORM_ENTITIES, {})
    return {
        entity_id: entity
        for entity_domain in SCHEDULE_ENTITY_DOMAINS
        for entity_id, entity in platform_entities.get(
            (entity_domain, DOMAIN), {}
        ).items()
        if isinstance(entity, DaikinScheduleDataEntity)
    }


def _entities_by_management_point[_EntityT: DaikinManagementPointEntity](
    entities: list[_EntityT],
) -> dict[tuple[str, str], _EntityT]:
    """Select one entity per Daikin management point."""
    selected: dict[tuple[str, str], _EntityT] = {}
    for entity in entities:
        selected.setdefault(entity.management_point_identity, entity)
    return selected
