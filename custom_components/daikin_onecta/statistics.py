"""Import Daikin's two-hour energy blocks as long-term statistics.

Daikin publishes energy per two-hour block of the installation's local day,
and only publishes the 22:00-24:00 block after its own day rollover, some time
after midnight. Sensors that sum the current day never see that block, so the
blocks of yesterday and today are written as external statistics instead. Each
poll rewrites both days, so a late block lands in its own hours of its own day.
Daikin doesn't report how a block is spread over its hours, so it is split
evenly over them, which keeps the hours in line with an hourly house meter.
"""

import asyncio
from dataclasses import dataclass
from datetime import datetime, time, timedelta, tzinfo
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

ENERGY_SOURCES = ("electrical", "gas", "thermal")
OPERATION_MODES = ("heating", "cooling")
DATA_TYPES = {"consumption": "consumption", "output": "production"}


@dataclass(frozen=True, slots=True)
class WrittenWindow:
    """The rows last written for one statistic."""

    window_start: datetime
    sum_before: float
    rows: list[tuple[datetime, float]]
    """(start, sum) of every written row, in order."""

    def stored_window(self, window_start: datetime) -> tuple[float, set[datetime]]:
        """Return the sum before a window and the rows written inside it."""
        before = [total for start, total in self.rows if start < window_start]
        return (
            before[-1] if before else self.sum_before,
            {start for start, _ in self.rows if start >= window_start},
        )


@dataclass(frozen=True, slots=True)
class BlockStatistics:
    """The statistic rows for one energy series."""

    metadata: StatisticMetaData
    window_start: datetime
    blocks: list[tuple[datetime, float]]
    """(hour, energy) of every hour covered by a reported block."""
    fingerprint: tuple[object, ...]


def installation_time_zone(device: DaikinOnectaDevice) -> tzinfo:
    """Return the gateway's time zone, falling back to Home Assistant's."""
    if (name := device.device.time_zone) and (zone := dt_util.get_time_zone(name)):
        return zone
    return dt_util.get_default_time_zone()


def _statistic_hour(start: datetime) -> datetime:
    """Return the whole UTC hour at which a local block is booked.

    Statistics start on a whole UTC hour. In time zones with a half- or
    quarter-hour offset the start is rounded up, which keeps a block inside its
    own local day: rounding down would book the 00:00 block at 23:30 or 23:15
    of the day before.
    """
    utc_start = dt_util.as_utc(start)
    hour = utc_start.replace(minute=0, second=0, microsecond=0)
    return hour if hour == utc_start else hour + timedelta(hours=1)


def _block_hours(start: datetime, value: float) -> list[tuple[datetime, float]]:
    """Split one block evenly over the whole UTC hours it covers.

    A block runs to the next block's local start, so on the days the clocks
    change it covers one or three hours instead of two.
    """
    end = start.replace(fold=0) + timedelta(hours=2)
    first = _statistic_hour(start)
    count = max(1, (_statistic_hour(end) - first) // timedelta(hours=1))
    share = value / count
    # The last hour takes the remainder, so the hours add up to the block.
    return [(first + timedelta(hours=index), share) for index in range(count - 1)] + [
        (first + timedelta(hours=count - 1), value - share * (count - 1))
    ]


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
    point_name = point_name or point.embedded_id
    # The gateway takes its name from its first named climate zone, so that
    # zone adds nothing.
    parts = [device.name] if device.name else []
    if point_name != device.name:
        parts.append(point_name)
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
    observed_at = device.device.updated_at
    result: list[BlockStatistics] = []
    for data_type, energy_data in (
        ("consumption", point.consumption),
        ("output", point.energy_output),
    ):
        if energy_data is None:
            continue
        result.extend(
            _series_statistics(
                device,
                point,
                data_type,
                energy_data,
                zone=zone,
                local_now=local_now,
                observed_at=observed_at,
            )
        )
    return result


def _statistic_metadata(
    device: DaikinOnectaDevice,
    point: ManagementPoint,
    series: tuple[str, str, str],
    unit: UnitOfEnergy,
) -> StatisticMetaData:
    """Return the metadata of one (data type, source, operation mode) series."""
    return StatisticMetaData(
        mean_type=StatisticMeanType.NONE,
        has_sum=True,
        name=_statistic_name(device, point, *series),
        source=DOMAIN,
        statistic_id=statistic_id(device, point, *series),
        unit_class=EnergyConverter.UNIT_CLASS,
        unit_of_measurement=unit,
    )


def _series_statistics(
    device: DaikinOnectaDevice,
    point: ManagementPoint,
    data_type: str,
    energy_data: EnergyData,
    *,
    zone: tzinfo,
    local_now: datetime,
    observed_at: datetime | None,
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
            today = energy_data.current_day(
                source, operation_mode, local_now, observed_at=observed_at
            )
            day_blocks = energy_data.day_blocks(
                source, operation_mode, local_now, observed_at=observed_at
            )
            # An empty list is a valid window without reported blocks; it still
            # has to reach the rewrite so stored blocks are zeroed.
            if today is None or day_blocks is None:
                continue
            # Around a clock change of two hours, two blocks can share a UTC
            # hour; their shares are added up so no energy is lost.
            hours: dict[datetime, float] = {}
            for block in day_blocks:
                for hour, share in _block_hours(block.start, block.value):
                    hours[hour] = hours.get(hour, 0.0) + share
            blocks = sorted(hours.items())
            metadata = _statistic_metadata(
                device, point, (data_type, source, operation_mode), unit
            )
            result.append(
                BlockStatistics(
                    metadata=metadata,
                    window_start=_statistic_hour(
                        datetime.combine(
                            today - timedelta(days=1), time(0), tzinfo=zone
                        )
                    ),
                    blocks=blocks,
                    # A renamed point is imported again so its name updates.
                    fingerprint=(today, unit, tuple(blocks), metadata["name"]),
                )
            )
    return result


def _stored_window(
    hass: HomeAssistant, identifier: str, window_start: datetime
) -> tuple[float, set[datetime]]:
    """Return the sum before the rewritten window and the rows stored in it.

    Runs in the recorder executor.
    """
    rows = statistics_during_period(
        hass, window_start, None, {identifier}, "hour", None, {"state", "sum"}
    ).get(identifier)
    if rows:
        # Every row in the window was written by this module, which stores the
        # block energy as state, so the first row tells the sum before it.
        first = rows[0]
        return (
            (first.get("sum") or 0.0) - (first.get("state") or 0.0),
            {dt_util.utc_from_timestamp(row["start"]) for row in rows},
        )
    last = get_last_statistics(hass, 1, identifier, False, {"sum"}).get(identifier)
    if last:
        return last[0].get("sum") or 0.0, set()
    return 0.0, set()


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
        # The recorder writes statistics from a queue, so reading them back
        # right after a write can miss it. The written rows are therefore kept
        # here, and the database is only read for the first import of a
        # statistic after Home Assistant started.
        self._written: dict[str, WrittenWindow] = {}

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
            # A refresh can add gateways while the import awaits the recorder.
            for device, point in list(iter_management_points(self._coordinator)):
                if not device.gateway_online:
                    continue
                for statistics in build_block_statistics(device, point, now):
                    await self._async_import_series(statistics)

    async def _async_import_series(self, statistics: BlockStatistics) -> None:
        """Rewrite yesterday and today for one energy series."""
        identifier = statistics.metadata["statistic_id"]
        if self._imported.get(identifier) == statistics.fingerprint:
            return
        written = self._written.get(identifier)
        if written is not None and written.window_start <= statistics.window_start:
            sum_before, stored = written.stored_window(statistics.window_start)
        else:
            sum_before, stored = await get_instance(self._hass).async_add_executor_job(
                _stored_window, self._hass, identifier, statistics.window_start
            )
        blocks = dict(statistics.blocks)
        # A stored block that Daikin no longer reports is rewritten as zero, so
        # the sums after it stay continuous.
        for start in stored - blocks.keys():
            blocks[start] = 0.0
        total = sum_before
        rows: list[StatisticData] = []
        written_rows: list[tuple[datetime, float]] = []
        for start, value in sorted(blocks.items()):
            total += value
            rows.append(StatisticData(start=start, state=value, sum=total))
            written_rows.append((start, total))
        if rows:
            async_add_external_statistics(self._hass, statistics.metadata, rows)
        self._imported[identifier] = statistics.fingerprint
        self._written[identifier] = WrittenWindow(
            statistics.window_start, sum_before, written_rows
        )
        _LOGGER.debug("Imported %s energy blocks for %s", len(rows), identifier)
