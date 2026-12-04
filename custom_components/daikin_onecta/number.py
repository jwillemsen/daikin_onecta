"""Number entities for Daikin Onecta."""

from typing import override

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from daikin_onecta import ClimateControl
from daikin_onecta.client import OnectaClient
from daikin_onecta.models import Setpoint

from .const import LEAVING_WATER_OFFSET, LEAVING_WATER_TEMPERATURE
from .coordinator import DaikinOnectaConfigEntry, OnectaDataUpdateCoordinator
from .device import DaikinOnectaDevice
from .discovery import has_settable_setpoint, primary_climate_setpoint
from .entity import (
    DaikinManagementPointEntity,
    EntityIdChecker,
    add_entities_on_coordinator_update,
    iter_management_points,
)
from .utils import (
    management_point_unique_id,
    round_temperature_to_step,
    temperature_unit_or_celsius,
)

PARALLEL_UPDATES = 1

LEAVING_WATER_OFFSET_DESCRIPTION = NumberEntityDescription(
    key="leaving_water_offset",
    translation_key="leaving_water_offset",
    device_class=NumberDeviceClass.TEMPERATURE_DELTA,
    mode=NumberMode.BOX,
)
LEAVING_WATER_TEMPERATURE_DESCRIPTION = NumberEntityDescription(
    key="leaving_water_temperature",
    translation_key="leaving_water_temperature",
    device_class=NumberDeviceClass.TEMPERATURE,
    mode=NumberMode.BOX,
)

# Fallback ranges used when Daikin does not report one.
_FALLBACK_RANGES: dict[str, tuple[float, float]] = {
    LEAVING_WATER_OFFSET: (-10.0, 10.0),
    LEAVING_WATER_TEMPERATURE: (5.0, 65.0),
}


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: DaikinOnectaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Daikin leaving-water numbers."""
    coordinator: OnectaDataUpdateCoordinator = config_entry.runtime_data
    add_entities_on_coordinator_update(
        hass,
        config_entry,
        coordinator,
        async_add_entities,
        lambda is_known: _create_numbers(coordinator, is_known),
    )


def _has_leaving_water_temperature_number(climate_control: ClimateControl) -> bool:
    """Return whether the absolute leaving-water target needs a number.

    It is a number when the zone's climate entity uses another target, such as
    the room temperature, and a mode can write it, such as fixed cooling.
    """
    return primary_climate_setpoint(
        climate_control
    ) != LEAVING_WATER_TEMPERATURE and has_settable_setpoint(
        climate_control, LEAVING_WATER_TEMPERATURE
    )


def _create_numbers(
    coordinator: OnectaDataUpdateCoordinator,
    is_known: EntityIdChecker,
) -> list[DaikinSetpointNumber]:
    """Create numbers for the leaving-water targets of each zone."""
    numbers: list[DaikinSetpointNumber] = []
    for device, point in iter_management_points(coordinator):
        if (climate_control := point.climate_control) is None:
            continue
        for setpoint_type, description, wanted in (
            (
                LEAVING_WATER_OFFSET,
                LEAVING_WATER_OFFSET_DESCRIPTION,
                LEAVING_WATER_OFFSET in climate_control.setpoint_types,
            ),
            (
                LEAVING_WATER_TEMPERATURE,
                LEAVING_WATER_TEMPERATURE_DESCRIPTION,
                _has_leaving_water_temperature_number(climate_control),
            ),
        ):
            if wanted and not is_known(
                Platform.NUMBER,
                management_point_unique_id(device.id, point.embedded_id, setpoint_type),
            ):
                numbers.append(
                    DaikinSetpointNumber(
                        device,
                        coordinator,
                        point.embedded_id,
                        setpoint_type,
                        description,
                    )
                )
    return numbers


class DaikinSetpointNumber(DaikinManagementPointEntity, NumberEntity):
    """Set a Daikin climate-control target that is not the climate target."""

    def __init__(
        self,
        device: DaikinOnectaDevice,
        coordinator: OnectaDataUpdateCoordinator,
        embedded_id: str,
        setpoint_type: str,
        description: NumberEntityDescription,
    ) -> None:
        """Initialize the number from the management point."""
        super().__init__(device, coordinator, embedded_id)
        self.entity_description = description
        self._setpoint_type = setpoint_type
        self._fallback_min, self._fallback_max = _FALLBACK_RANGES[setpoint_type]
        self._attr_unique_id = management_point_unique_id(
            self._device_id, embedded_id, setpoint_type
        )
        self._is_settable = False
        self.update_state()

    def _climate_control(self) -> ClimateControl | None:
        """Return the current typed climate-control data."""
        point = self._management_point
        return point.climate_control if point is not None else None

    def _current_setpoint(self) -> tuple[str, Setpoint] | None:
        """Return the target for the current operation mode."""
        climate_control = self._climate_control()
        if (
            climate_control is None
            or (operation_mode := climate_control.current_operation_mode) is None
            or (
                setpoint := climate_control.setpoint(
                    self._setpoint_type, operation_mode
                )
            )
            is None
        ):
            return None
        return operation_mode, setpoint

    @override
    def update_state(self) -> None:
        """Refresh the value and range from the current operation mode."""
        current = self._current_setpoint()
        setpoint = current[1] if current is not None else None
        self._is_settable = setpoint is not None and setpoint.settable
        self._attr_native_value = (
            float(setpoint.value)
            if setpoint is not None and setpoint.value is not None
            else None
        )
        self._attr_native_min_value = (
            float(setpoint.min_value)
            if setpoint is not None and setpoint.min_value is not None
            else self._fallback_min
        )
        self._attr_native_max_value = (
            float(setpoint.max_value)
            if setpoint is not None and setpoint.max_value is not None
            else self._fallback_max
        )
        self._attr_native_step = (
            float(setpoint.step_value)
            if setpoint is not None and setpoint.step_value is not None
            else 1.0
        )
        self._attr_native_unit_of_measurement = temperature_unit_or_celsius(
            setpoint.unit if setpoint is not None else None
        )

    @property
    @override
    def available(self) -> bool:
        """Return whether the target can be changed in the current mode."""
        if (
            self._setpoint_type == LEAVING_WATER_TEMPERATURE
            and (climate_control := self._climate_control()) is not None
            and primary_climate_setpoint(climate_control) == LEAVING_WATER_TEMPERATURE
        ):
            # The climate entity controls it after a control-mode change.
            return False
        return super().available and self._is_settable

    @override
    async def async_set_native_value(self, value: float) -> None:
        """Set the target in the current Daikin operation mode."""
        current = self._current_setpoint()
        if current is None or not current[1].settable:
            self._raise_service_validation_error("climate_temperature_unavailable")
        operation_mode, setpoint = current
        rounded_value = round_temperature_to_step(
            value,
            setpoint.step_value,
            setpoint.min_value,
            setpoint.max_value,
            default_step=1,
            fallback_minimum=self._fallback_min,
            fallback_maximum=self._fallback_max,
        )
        if rounded_value == setpoint.value:
            return

        await self._async_execute_sub_client_command(
            OnectaClient.climate_control,
            lambda climate: climate.set_temperature(
                operation_mode, self._setpoint_type, rounded_value
            ),
            "set_temperature_failed",
        )
        if (climate_control := self._climate_control()) is not None and (
            updated_setpoint := climate_control.setpoint(
                self._setpoint_type, operation_mode
            )
        ) is not None:
            updated_setpoint.value = rounded_value
            self._publish_write_update()
