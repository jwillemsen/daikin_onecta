"""Services for Daikin Onecta."""

from collections.abc import Callable, Coroutine
from datetime import date
from enum import StrEnum
from functools import partial
from typing import Any, cast

from homeassistant.components.climate import DOMAIN as CLIMATE_DOMAIN
from homeassistant.core import (
    EntityServiceResponse,
    HassJobType,
    HomeAssistant,
    ServiceCall,
    SupportsResponse,
    callback,
)
from homeassistant.helpers import (
    config_validation as cv,
    entity_platform,
    service,
    target,
)
from homeassistant.helpers.entity import Entity
from homeassistant.util.json import JsonObjectType
import probatio

from .climate import DaikinClimate
from .const import DOMAIN
from .entity import DaikinManagementPointEntity, DaikinScheduleEntity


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
        entities: list[DaikinScheduleEntity],
        _service_call: ServiceCall,
        explicit_entity_ids: set[str],
    ) -> EntityServiceResponse:
        """Return the raw schedule definitions for each selected point."""
        schedule_entities = _schedule_entities_by_management_point(
            entities, explicit_entity_ids
        )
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
        entities: list[DaikinScheduleEntity],
        service_call: ServiceCall,
        explicit_entity_ids: set[str],
    ) -> None:
        """Replace the schedules on each selected point with supplied raw data."""
        schedule_data: dict[str, Any] = service_call.data[
            OnectaServiceArgument.SCHEDULES
        ]
        schedule_entities = _schedule_entities_by_management_point(
            entities, explicit_entity_ids
        )
        # Validate every point before issuing any cloud writes.
        for entity in schedule_entities.values():
            entity.validate_schedule_data(schedule_data)
        for entity in schedule_entities.values():
            await entity.async_write_schedule_data(schedule_data)

    _async_register_schedule_service(
        hass,
        OnectaService.SET_SCHEDULE_DATA,
        func=async_set_schedule_data,
        schema={probatio.Required(OnectaServiceArgument.SCHEDULES): dict},
    )


# Schedules exist on climate, water heater and fan entities, while Home
# Assistant's batched platform helper accepts one entity domain. The entities
# come from this integration's entity platforms instead, and Home Assistant's
# batched entity call still resolves the targets and checks permissions and
# availability. That call drops the target from the service data, so the
# explicitly named entity IDs are read first and passed on to the handler.
@callback
def _async_register_schedule_service(
    hass: HomeAssistant,
    service_name: str,
    *,
    func: Callable[
        [list[DaikinScheduleEntity], ServiceCall, set[str]],
        Coroutine[Any, Any, EntityServiceResponse | None],
    ],
    schema: dict[Any, Any],
    supports_response: SupportsResponse = SupportsResponse.NONE,
) -> None:
    """Register a batched action for every entity that carries a schedule."""

    async def async_handle(call: ServiceCall) -> EntityServiceResponse | None:
        """Resolve the targets and run the action on the selected entities."""
        # A group counts as an indirect target, like an area, so its
        # members are not treated as explicitly named.
        explicit_entity_ids = target.async_extract_referenced_entity_ids(
            hass, target.TargetSelection(call.data), expand_group=False
        ).referenced

        async def async_run(
            entities: list[DaikinScheduleEntity], batched_call: ServiceCall
        ) -> EntityServiceResponse | None:
            return await func(entities, batched_call, explicit_entity_ids)

        return await service.batched_entity_service_call(
            hass,
            partial(_schedule_entities, hass),
            async_run,  # type: ignore[arg-type]
            call,
        )

    hass.services.async_register(
        DOMAIN,
        service_name,
        async_handle,
        cv.make_entity_service_schema(schema),
        supports_response,
        job_type=HassJobType.Coroutinefunction,
    )


@callback
def _schedule_entities(hass: HomeAssistant) -> dict[str, Entity]:
    """Return this integration's entities that carry a schedule."""
    return {
        entity_id: entity
        for platform in entity_platform.async_get_platforms(hass, DOMAIN)
        for entity_id, entity in platform.entities.items()
        if isinstance(entity, DaikinScheduleEntity)
    }


# An area, device or label can also match entities without a schedule, such as
# a tank whose heat-up mode has no schedule. Those are skipped, unless none of
# the targets has a schedule. An entity named explicitly must have a schedule,
# so a mixed list never applies only part of a change.
def _schedule_entities_by_management_point(
    entities: list[DaikinScheduleEntity], explicit_entity_ids: set[str]
) -> dict[tuple[str, str], DaikinScheduleEntity]:
    """Select one entity per management point that has a schedule."""
    for entity in entities:
        if entity.entity_id in explicit_entity_ids:
            entity.ensure_schedule()
    selected = _entities_by_management_point(entities)
    with_schedule = {
        identity: entity for identity, entity in selected.items() if entity.has_schedule
    }
    if not with_schedule:
        for entity in selected.values():
            entity.ensure_schedule()
    return with_schedule


def _entities_by_management_point[_EntityT: DaikinManagementPointEntity](
    entities: list[_EntityT],
) -> dict[tuple[str, str], _EntityT]:
    """Select one entity per Daikin management point."""
    selected: dict[tuple[str, str], _EntityT] = {}
    for entity in entities:
        selected.setdefault(entity.management_point_identity, entity)
    return selected
