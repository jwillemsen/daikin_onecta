"""Import Daikin's two-hour energy blocks as long-term statistics.

Daikin publishes energy per two-hour block of the installation's local day,
and only publishes the 22:00-24:00 block after its own day rollover, some time
after midnight. Sensors that sum the current day never see that block, so the
blocks of yesterday and today are written as external statistics instead. Each
poll rewrites both days, so a late block lands in its own hour of its own day.
"""

import asyncio
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
import logging

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
    statistics_during_period,
)
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util, slugify
from homeassistant.util.unit_conversion import EnergyConverter

from daikin_onecta.models import EnergyData, ManagementPoint

from .const import DOMAIN
from .coordinator import DaikinOnectaConfigEntry, OnectaDataUpdateCoordinator
from .device import DaikinOnectaDevice
from .entity import iter_management_points

_LOGGER = logging.getLogger(__name__)

BLOCKS_PER_DAY = 12
BLOCK_HOURS = 2
DAYS_PER_WEEK = 7

# Daikin rolls its day over between about 00:30 and 01:30 local time. Before
# this hour it is unknown whether the arrays still describe yesterday.
ROLLOVER_SETTLED = time(3)

ENERGY_SOURCES = ("electrical", "gas", "thermal")
OPERATION_MODES = ("heating", "cooling")
DATA_TYPES = {"consumption": "consumption", "output": "production"}


@dataclass(frozen=True, slots=True)
class BlockStatistics:
    """The statistic rows for one energy series."""

    metadata: StatisticMetaData
    window_start: datetime
    blocks: list[tuple[datetime, float]]
    fingerprint: tuple[object, ...]


def installation_time_zone(device: DaikinOnectaDevice) -> tzinfo:
    """Return the gateway's time zone, falling back to Home Assistant's."""
    gateway = device.device.gateway_management_point
    if gateway is not None and (characteristic := gateway.characteristic("timeZone")):
        value = characteristic.value
        if isinstance(value, str) and (zone := dt_util.get_time_zone(value)):
            return zone
    return dt_util.get_default_time_zone()


def daikin_today(week: list[int | float | None] | None, now: datetime) -> date | None:
    """Return the local day that Daikin's current-day blocks describe.

    Returns None while that is uncertain: before Daikin's rollover has settled,
    or when the weekly array shows that Daikin's current day is not today, for
    example because the gateway stopped reporting.
    """
    if now.time() < ROLLOVER_SETTLED:
        return None
    today = now.date()
    if week is not None:
        if len(week) != 2 * DAYS_PER_WEEK:
            return None
        # The second half is this week, Monday first, with null future days.
        reported = [
            index
            for index, value in enumerate(week[DAYS_PER_WEEK:])
            if value is not None
        ]
        if not reported or reported[-1] != today.weekday():
            return None
    return today


def _block_start(day: date, block: int, zone: tzinfo) -> datetime:
    """Return the UTC hour in which a local two-hour block starts."""
    local_start = datetime.combine(day, time(block * BLOCK_HOURS), tzinfo=zone)
    # Statistics start on a whole UTC hour, also in half-hour time zones.
    return dt_util.as_utc(local_start).replace(minute=0, second=0, microsecond=0)


def statistic_id(
    device: DaikinOnectaDevice,
    point: ManagementPoint,
    data_type: str,
    source: str,
    operation_mode: str,
) -> str:
    """Return the external statistic ID for one energy series."""
    object_id = "_".join(
        slugify(part)
        for part in (device.id, point.embedded_id, data_type, source, operation_mode)
    )
    return f"{DOMAIN}:{object_id}"


def _statistic_name(
    device: DaikinOnectaDevice,
    point: ManagementPoint,
    data_type: str,
    source: str,
    operation_mode: str,
) -> str:
    """Return a readable name for one energy series."""
    point_name = ""
    if point.name is not None and isinstance(point.name.value, str):
        point_name = point.name.value.removeprefix(f"{device.name}: ")
    # Unnamed points, such as a hot-water tank next to a climate zone, are
    # told apart by their embedded ID.
    parts = [device.name, point_name or point.embedded_id]
    parts.extend((operation_mode, source, DATA_TYPES[data_type]))
    return " ".join(parts)


def build_block_statistics(
    device: DaikinOnectaDevice,
    point: ManagementPoint,
    now: datetime,
) -> list[BlockStatistics]:
    """Return the statistic rows of yesterday and today for a management point."""
    zone = installation_time_zone(device)
    local_now = now.astimezone(zone)
    result: list[BlockStatistics] = []
    for data_type, energy_data in (
        ("consumption", point.consumption),
        ("output", point.energy_output),
    ):
        if energy_data is None:
            continue
        result.extend(
            _series_statistics(
                device, point, data_type, energy_data, zone=zone, local_now=local_now
            )
        )
    return result


def _series_statistics(
    device: DaikinOnectaDevice,
    point: ManagementPoint,
    data_type: str,
    energy_data: EnergyData,
    *,
    zone: tzinfo,
    local_now: datetime,
) -> list[BlockStatistics]:
    """Return the statistic rows for every series of one energy data type."""
    result: list[BlockStatistics] = []
    for source in ENERGY_SOURCES:
        if (energy_source := energy_data.source(source)) is None:
            continue
        try:
            unit = UnitOfEnergy(energy_source.unit or UnitOfEnergy.KILO_WATT_HOUR)
        except ValueError:
            continue
        for operation_mode in OPERATION_MODES:
            day = energy_data.values(source, operation_mode, "day")
            if day is None or len(day) != 2 * BLOCKS_PER_DAY:
                continue
            week = energy_data.values(source, operation_mode, "week")
            if (today := daikin_today(week, local_now)) is None:
                continue
            yesterday = today - timedelta(days=1)
            blocks = [
                (
                    _block_start(
                        yesterday if index < BLOCKS_PER_DAY else today,
                        index % BLOCKS_PER_DAY,
                        zone,
                    ),
                    float(value),
                )
                for index, value in enumerate(day)
                if value is not None
            ]
            if not blocks:
                continue
            identifier = statistic_id(device, point, data_type, source, operation_mode)
            result.append(
                BlockStatistics(
                    metadata=StatisticMetaData(
                        mean_type=StatisticMeanType.NONE,
                        has_sum=True,
                        name=_statistic_name(
                            device, point, data_type, source, operation_mode
                        ),
                        source=DOMAIN,
                        statistic_id=identifier,
                        unit_class=EnergyConverter.UNIT_CLASS,
                        unit_of_measurement=unit,
                    ),
                    window_start=_block_start(yesterday, 0, zone),
                    blocks=blocks,
                    fingerprint=(today, unit, tuple(day)),
                )
            )
    return result


def _sum_before(hass: HomeAssistant, identifier: str, window_start: datetime) -> float:
    """Return the cumulative sum of a statistic before the rewritten window.

    Runs in the recorder executor.
    """
    rows = statistics_during_period(
        hass, window_start, None, {identifier}, "hour", None, {"state", "sum"}
    ).get(identifier)
    if rows:
        # Every row in the window was written by this module, which stores the
        # block energy as state, so the first row tells the sum before it.
        first = rows[0]
        return (first.get("sum") or 0.0) - (first.get("state") or 0.0)
    last = get_last_statistics(hass, 1, identifier, False, {"sum"}).get(identifier)
    if last:
        return last[0].get("sum") or 0.0
    return 0.0


class EnergyStatisticsImporter:
    """Write the two-hour energy blocks after each coordinator update."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: DaikinOnectaConfigEntry,
        coordinator: OnectaDataUpdateCoordinator,
    ) -> None:
        """Initialize the importer."""
        self._hass = hass
        self._config_entry = config_entry
        self._coordinator = coordinator
        self._lock = asyncio.Lock()
        self._imported: dict[str, tuple[object, ...]] = {}

    @callback
    def async_schedule_import(self) -> None:
        """Import the latest blocks in the background."""
        if "recorder" not in self._hass.config.components:
            return
        self._config_entry.async_create_background_task(
            self._hass,
            self.async_import(),
            f"{DOMAIN} energy statistics import",
        )

    async def async_import(self) -> None:
        """Write the blocks of every series that changed since the last import."""
        async with self._lock:
            now = dt_util.utcnow()
            for device, point in iter_management_points(self._coordinator):
                if not device.gateway_online:
                    continue
                for statistics in build_block_statistics(device, point, now):
                    await self._async_import_series(statistics)

    async def _async_import_series(self, statistics: BlockStatistics) -> None:
        """Rewrite yesterday and today for one energy series."""
        identifier = statistics.metadata["statistic_id"]
        if self._imported.get(identifier) == statistics.fingerprint:
            return
        total = await get_instance(self._hass).async_add_executor_job(
            _sum_before, self._hass, identifier, statistics.window_start
        )
        rows: list[StatisticData] = []
        for start, value in sorted(statistics.blocks):
            total += value
            rows.append(StatisticData(start=start, state=value, sum=total))
        async_add_external_statistics(self._hass, statistics.metadata, rows)
        self._imported[identifier] = statistics.fingerprint
        _LOGGER.debug("Imported %s energy blocks for %s", len(rows), identifier)
