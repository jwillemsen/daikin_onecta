"""Tests for importing Daikin's two-hour energy blocks as statistics."""

from datetime import date, datetime, timedelta
from itertools import pairwise
from typing import Any
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

from daikin_onecta.models import Characteristic, GatewayDevice, ManagementPoint
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import Recorder
from homeassistant.components.recorder.statistics import (
    StatisticsRow,
    statistics_during_period,
)
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.recorder.common import async_wait_recording_done
from pytest_homeassistant.typing import RecorderInstanceContextManager

from custom_components.daikin_onecta.device import DaikinOnectaDevice
from custom_components.daikin_onecta.statistics import (
    _block_hours,
    _statistic_hour,
    build_block_statistics,
    installation_time_zone,
    statistic_id,
)

from .platform_helpers import _async_setup_fixture, _load_gateway_devices

AMSTERDAM = ZoneInfo("Europe/Amsterdam")
# Monday, matching the weekly arrays of the altherma3m fixture.
MONDAY_AFTERNOON = datetime(2026, 11, 30, 15, 0, tzinfo=AMSTERDAM)
TUESDAY_MORNING = datetime(2026, 12, 1, 10, 0, tzinfo=AMSTERDAM)

# Daikin's arrays after the rollover to Tuesday: Monday's blocks moved to the
# first half and include the late 22:00-24:00 block.
TUESDAY_DAY = [0, 1, 1, 1, 1, 0, 0, 2, 3, 1, 1, 2, 1, 1, 1, 1, 1, *[None] * 7]
TUESDAY_WEEK = [13, 10, 8, 5, 4, 11, 10, 13, 5, *[None] * 5]


@pytest.fixture
def mock_recorder_before_hass(
    async_test_recorder: RecorderInstanceContextManager,
) -> None:
    """Prepare the recorder database before Home Assistant starts."""


def _gateway(
    *,
    time_zone: str | None = "Europe/Amsterdam",
    updated_at: datetime = MONDAY_AFTERNOON,
) -> GatewayDevice:
    """Return the altherma3m gateway, updated at a time and in a time zone."""
    gateway = _load_gateway_devices("altherma3m")[0]
    gateway.timestamp = dt_util.as_utc(updated_at).isoformat()
    if time_zone is not None:
        point = gateway.gateway_management_point
        assert point is not None
        point.characteristics["timeZone"] = Characteristic(value=time_zone)
    return gateway


def _heating_point(gateway: GatewayDevice) -> ManagementPoint:
    """Return the climate-control point of the altherma3m gateway."""
    return gateway.management_points_by_type("climateControl")[0]


def _set_heating_series(
    gateway: GatewayDevice, day: list[Any], week: list[Any] | None
) -> None:
    """Replace the electrical heating series of the climate-control point."""
    point = _heating_point(gateway)
    assert point.consumption_data is not None
    electrical = point.consumption_data.value.electrical
    assert electrical is not None
    assert electrical.heating is not None
    electrical.heating.day = day
    electrical.heating.week = week


@pytest.mark.parametrize(
    ("time_zone", "expected"),
    [
        ("Europe/Amsterdam", "Europe/Amsterdam"),
        ("Not/AZone", "US/Pacific"),
        (None, "US/Pacific"),
    ],
)
async def test_installation_time_zone(
    hass: HomeAssistant, time_zone: str | None, expected: str
) -> None:
    """The gateway's time zone is used when it is valid."""
    await hass.config.async_set_time_zone("US/Pacific")
    device = DaikinOnectaDevice(_gateway(time_zone=time_zone))
    assert str(installation_time_zone(device)) == expected


def test_statistic_hour_in_half_hour_zone() -> None:
    """A block that does not start on a whole UTC hour is rounded up."""
    # India is UTC+05:30, so local midnight is 18:30 UTC; 18:00 UTC would be
    # 23:30 on the day before.
    assert _statistic_hour(
        datetime(2026, 11, 30, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    ) == datetime(2026, 11, 29, 19, tzinfo=dt_util.UTC)
    assert _statistic_hour(datetime(2026, 11, 30, 0, tzinfo=AMSTERDAM)) == datetime(
        2026, 11, 29, 23, tzinfo=dt_util.UTC
    )


@pytest.mark.parametrize(
    "time_zone", ["Asia/Kolkata", "Asia/Kathmandu", "America/St_Johns"]
)
def test_blocks_stay_on_their_local_day_in_offset_zones(time_zone: str) -> None:
    """In half- and quarter-hour zones each block is booked on its own day."""
    zone = ZoneInfo(time_zone)
    now = datetime(2026, 11, 30, 15, 0, tzinfo=zone)
    gateway = _gateway(time_zone=time_zone, updated_at=now)
    _set_heating_series(gateway, [1] * 24, [0] * 7 + [1] + [None] * 6)

    (statistics,) = build_block_statistics(
        DaikinOnectaDevice(gateway), _heating_point(gateway), now
    )

    local_days = [start.astimezone(zone).date() for start, _ in statistics.blocks]
    # Every block is split over its two hours.
    assert local_days == [date(2026, 11, 29)] * 24 + [date(2026, 11, 30)] * 24
    assert statistics.window_start.astimezone(zone).date() == date(2026, 11, 29)


def _utc(*args: int) -> datetime:
    """Return a UTC datetime."""
    return datetime(*args, tzinfo=dt_util.UTC)


@pytest.mark.parametrize(
    ("start", "value", "expected"),
    [
        pytest.param(
            datetime(2026, 11, 30, 8, tzinfo=AMSTERDAM),
            3.0,
            [(_utc(2026, 11, 30, 7), 1.5), (_utc(2026, 11, 30, 8), 1.5)],
            id="two_hours",
        ),
        pytest.param(
            # The clocks go from 02:00 to 03:00, so this block is one hour.
            datetime(2026, 3, 29, 2, tzinfo=AMSTERDAM),
            1.0,
            [(_utc(2026, 3, 29, 1), 1.0)],
            id="clocks_forward",
        ),
        pytest.param(
            datetime(2026, 3, 29, 0, tzinfo=AMSTERDAM),
            2.0,
            [(_utc(2026, 3, 28, 23), 1.0), (_utc(2026, 3, 29, 0), 1.0)],
            id="before_clocks_forward",
        ),
        pytest.param(
            # The clocks go from 03:00 back to 02:00, so this block is three
            # hours; the last hour takes the remainder of the split.
            datetime(2026, 10, 25, 2, tzinfo=AMSTERDAM),
            1.0,
            [
                (_utc(2026, 10, 25, 0), 1 / 3),
                (_utc(2026, 10, 25, 1), 1 / 3),
                (_utc(2026, 10, 25, 2), 1.0 - 2 * (1 / 3)),
            ],
            id="clocks_back",
        ),
        pytest.param(
            # Local midnight is 18:30 UTC; both hours are rounded up.
            datetime(2026, 11, 30, 0, tzinfo=ZoneInfo("Asia/Kolkata")),
            1.0,
            [(_utc(2026, 11, 29, 19), 0.5), (_utc(2026, 11, 29, 20), 0.5)],
            id="half_hour_zone",
        ),
    ],
)
def test_block_hours(
    start: datetime, value: float, expected: list[tuple[datetime, float]]
) -> None:
    """A block is split evenly over the whole UTC hours it covers."""
    assert _block_hours(start, value) == expected
    assert sum(share for _, share in _block_hours(start, value)) == value


TROLL = ZoneInfo("Antarctica/Troll")


@pytest.mark.parametrize(
    ("now", "yesterday_hours"),
    [
        pytest.param(datetime(2026, 3, 30, 15, 0, tzinfo=AMSTERDAM), 23, id="spring"),
        pytest.param(datetime(2026, 10, 26, 15, 0, tzinfo=AMSTERDAM), 25, id="autumn"),
        # Troll moves its clocks two hours forward, so the 02:00 and 04:00
        # blocks share a UTC hour.
        pytest.param(datetime(2026, 3, 30, 15, 0, tzinfo=TROLL), 22, id="two_hours"),
    ],
)
def test_blocks_cover_each_hour_once_on_clock_change_days(
    now: datetime, yesterday_hours: int
) -> None:
    """On a clock change day the blocks cover every hour once and keep the total."""
    zone = now.tzinfo
    assert isinstance(zone, ZoneInfo)
    gateway = _gateway(time_zone=zone.key, updated_at=now)
    _set_heating_series(gateway, [1] * 24, [0] * 7 + [1] + [None] * 6)

    (statistics,) = build_block_statistics(
        DaikinOnectaDevice(gateway), _heating_point(gateway), now
    )

    hours = [start for start, _ in statistics.blocks]
    assert hours[0] == statistics.window_start
    assert all(
        later - earlier == timedelta(hours=1) for earlier, later in pairwise(hours)
    )
    assert len(hours) == yesterday_hours + 24
    yesterday = [
        value
        for start, value in statistics.blocks
        if start.astimezone(zone).date() == now.date() - timedelta(days=1)
    ]
    assert len(yesterday) == yesterday_hours
    assert sum(yesterday) == pytest.approx(12.0)


def test_build_block_statistics_skips_data_not_updated_today() -> None:
    """Data the cloud last received on another day is not imported."""
    gateway = _gateway(updated_at=MONDAY_AFTERNOON - timedelta(days=7))

    assert (
        build_block_statistics(
            DaikinOnectaDevice(gateway), _heating_point(gateway), MONDAY_AFTERNOON
        )
        == []
    )


def test_build_block_statistics() -> None:
    """Yesterday's and today's reported blocks become statistic rows."""
    gateway = _gateway()
    device = DaikinOnectaDevice(gateway)
    point = _heating_point(gateway)

    (statistics,) = build_block_statistics(device, point, MONDAY_AFTERNOON)

    assert statistics.metadata["statistic_id"] == statistic_id(
        device, point, "consumption", "electrical", "heating"
    )
    assert statistics.metadata["statistic_id"] == (
        "daikin_onecta:00000000_0000_4000_8000_000000000121"
        "_climatecontrolmainzone_consumption_electrical_heating"
    )
    assert statistics.metadata["name"] == (
        f"{device.name} climateControlMainZone heating electrical consumption"
    )
    assert statistics.metadata["unit_of_measurement"] == "kWh"
    assert statistics.window_start == datetime(2026, 11, 28, 23, tzinfo=dt_util.UTC)
    # Yesterday's twelve blocks and today's seven reported blocks, each split
    # evenly over its two hours.
    assert len(statistics.blocks) == 38
    assert statistics.blocks[0:2] == [
        (datetime(2026, 11, 28, 23, tzinfo=dt_util.UTC), 0.5),
        (datetime(2026, 11, 29, 0, tzinfo=dt_util.UTC), 0.5),
    ]
    assert statistics.blocks[22:24] == [
        (datetime(2026, 11, 29, 21, tzinfo=dt_util.UTC), 0.5),
        (datetime(2026, 11, 29, 22, tzinfo=dt_util.UTC), 0.5),
    ]
    assert statistics.blocks[24] == (
        datetime(2026, 11, 29, 23, tzinfo=dt_util.UTC),
        0.0,
    )


def test_build_block_statistics_skips_unusable_series() -> None:
    """Series with a short day or in another unit are skipped."""
    gateway = _gateway()
    device = DaikinOnectaDevice(gateway)
    point = _heating_point(gateway)

    # A valid day without any reported block still yields the series, so
    # stored blocks can be zeroed.
    _set_heating_series(gateway, [None] * 24, None)
    (statistics,) = build_block_statistics(device, point, MONDAY_AFTERNOON)
    assert statistics.blocks == []

    _set_heating_series(gateway, [1] * 12, None)
    assert build_block_statistics(device, point, MONDAY_AFTERNOON) == []

    _set_heating_series(gateway, [1] * 24, None)
    assert point.consumption_data is not None
    assert point.consumption_data.value.electrical is not None
    point.consumption_data.value.electrical.unit = "m³"
    assert build_block_statistics(device, point, MONDAY_AFTERNOON) == []


def test_build_block_statistics_names_the_management_point() -> None:
    """A named management point is part of the statistic name."""
    gateway = _gateway()
    device = DaikinOnectaDevice(gateway)
    point = _heating_point(gateway)
    point.name = Characteristic(value=f"{device.name}: Floor heating")

    (statistics,) = build_block_statistics(device, point, MONDAY_AFTERNOON)

    assert statistics.metadata["name"] == (
        f"{device.name} Floor heating heating electrical consumption"
    )


def test_build_block_statistics_skips_the_gateway_name() -> None:
    """A management point named like its gateway is not repeated."""
    gateway = _gateway()
    device = DaikinOnectaDevice(gateway)
    point = _heating_point(gateway)
    point.name = Characteristic(value=device.name)

    (statistics,) = build_block_statistics(device, point, MONDAY_AFTERNOON)

    assert statistics.metadata["name"] == (
        f"{device.name} heating electrical consumption"
    )


def test_build_block_statistics_unnamed_gateway_keeps_the_embedded_id() -> None:
    """An unnamed point on an unnamed gateway keeps its embedded ID."""
    gateway = _gateway()
    device = DaikinOnectaDevice(gateway)
    device.name = ""
    point = _heating_point(gateway)
    point.name = None

    (statistics,) = build_block_statistics(device, point, MONDAY_AFTERNOON)

    assert statistics.metadata["name"] == (
        "climateControlMainZone heating electrical consumption"
    )


def test_build_block_statistics_fingerprint_follows_the_name() -> None:
    """Renaming a point changes the fingerprint, so the new name is imported."""
    gateway = _gateway()
    device = DaikinOnectaDevice(gateway)
    point = _heating_point(gateway)

    (before,) = build_block_statistics(device, point, MONDAY_AFTERNOON)
    point.name = Characteristic(value=f"{device.name}: Floor heating")
    (after,) = build_block_statistics(device, point, MONDAY_AFTERNOON)

    assert after.blocks == before.blocks
    assert after.fingerprint != before.fingerprint


async def _async_statistic_rows(
    hass: HomeAssistant, identifier: str
) -> list[tuple[datetime, float | None, float | None]]:
    """Return the (start, state, sum) rows of an imported statistic."""
    await async_wait_recording_done(hass)

    def read_rows() -> dict[str, list[StatisticsRow]]:
        return statistics_during_period(
            hass,
            datetime(2026, 11, 1, tzinfo=dt_util.UTC),
            None,
            {identifier},
            "hour",
            None,
            {"state", "sum"},
        )

    rows = await hass.async_add_executor_job(read_rows)
    return [
        (dt_util.utc_from_timestamp(row["start"]), row["state"], row["sum"])
        for row in rows.get(identifier, [])
    ]


async def test_import_rewrites_late_block_into_its_own_day(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The late 22:00-24:00 block is booked on the day it belongs to."""
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to(MONDAY_AFTERNOON)
    gateway = _gateway()
    device = DaikinOnectaDevice(gateway)
    identifier = statistic_id(
        device, _heating_point(gateway), "consumption", "electrical", "heating"
    )

    await _async_setup_fixture(
        hass, config_entry, "altherma3m", gateway_devices=[gateway]
    )
    await hass.async_block_till_done()

    rows = await _async_statistic_rows(hass, identifier)
    assert len(rows) == 38
    # Sunday adds up to 10 kWh, Monday so far to 4 kWh.
    assert rows[23] == (datetime(2026, 11, 29, 22, tzinfo=dt_util.UTC), 0.5, 10.0)
    assert rows[-1] == (datetime(2026, 11, 30, 12, tzinfo=dt_util.UTC), 0.0, 14.0)

    tuesday = _gateway(updated_at=TUESDAY_MORNING)
    _set_heating_series(tuesday, TUESDAY_DAY, TUESDAY_WEEK)
    freezer.move_to(TUESDAY_MORNING)
    with patch(
        "custom_components.daikin_onecta.coordinator.OnectaClient.get_gateway_devices",
        return_value=[tuesday],
    ):
        await config_entry.runtime_data.async_refresh()
        await hass.async_block_till_done()

    rows = await _async_statistic_rows(hass, identifier)
    # Sunday is left alone; Monday is rewritten with all twelve blocks.
    assert rows[23] == (datetime(2026, 11, 29, 22, tzinfo=dt_util.UTC), 0.5, 10.0)
    assert rows[46:48] == [
        (datetime(2026, 11, 30, 21, tzinfo=dt_util.UTC), 1.0, 22.0),
        (datetime(2026, 11, 30, 22, tzinfo=dt_util.UTC), 1.0, 23.0),
    ]
    assert rows[-1] == (datetime(2026, 12, 1, 8, tzinfo=dt_util.UTC), 0.5, 28.0)
    assert len(rows) == 58


async def test_import_skips_unchanged_series_and_offline_gateways(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Unchanged arrays are not rewritten and offline gateways are skipped."""
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to(MONDAY_AFTERNOON)
    gateway = _gateway()

    await _async_setup_fixture(
        hass, config_entry, "altherma3m", gateway_devices=[gateway]
    )
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)

    with patch(
        "custom_components.daikin_onecta.statistics.async_add_external_statistics"
    ) as add_statistics:
        await config_entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    add_statistics.assert_not_called()

    offline = _gateway()
    offline.cloud_connection = Characteristic(value=False)
    _set_heating_series(offline, [5] * 24, None)
    with (
        patch(
            "custom_components.daikin_onecta.coordinator.OnectaClient.get_gateway_devices",
            return_value=[offline],
        ),
        patch(
            "custom_components.daikin_onecta.statistics.async_add_external_statistics"
        ) as add_statistics,
    ):
        await config_entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    add_statistics.assert_not_called()


async def test_import_needs_the_recorder(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Without the recorder nothing is imported."""
    freezer.move_to(MONDAY_AFTERNOON)
    with patch(
        "custom_components.daikin_onecta.statistics.async_add_external_statistics"
    ) as add_statistics:
        await _async_setup_fixture(
            hass, config_entry, "altherma3m", gateway_devices=[_gateway()]
        )
        await hass.async_block_till_done()
    add_statistics.assert_not_called()


async def test_import_continues_the_sum_after_a_gap(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """After days without polls the sum continues from the last row."""
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to(MONDAY_AFTERNOON)
    gateway = _gateway()
    identifier = statistic_id(
        DaikinOnectaDevice(gateway),
        _heating_point(gateway),
        "consumption",
        "electrical",
        "heating",
    )
    await _async_setup_fixture(
        hass, config_entry, "altherma3m", gateway_devices=[gateway]
    )
    await hass.async_block_till_done()
    assert (await _async_statistic_rows(hass, identifier))[-1][2] == 14.0

    thursday = _gateway(updated_at=datetime(2026, 12, 3, 9, 0, tzinfo=AMSTERDAM))
    _set_heating_series(
        thursday, [1] * 17 + [None] * 7, [0] * 7 + [1, 1, 12, 5] + [None] * 3
    )
    freezer.move_to(datetime(2026, 12, 3, 10, 0, tzinfo=AMSTERDAM))
    with patch(
        "custom_components.daikin_onecta.coordinator.OnectaClient.get_gateway_devices",
        return_value=[thursday],
    ):
        await config_entry.runtime_data.async_refresh()
        await hass.async_block_till_done()

    rows = await _async_statistic_rows(hass, identifier)
    assert len(rows) == 2 * (19 + 17)
    # Wednesday 00:00 continues from Monday's last sum.
    assert rows[38] == (datetime(2026, 12, 1, 23, tzinfo=dt_util.UTC), 0.5, 14.5)
    assert rows[-1][2] == 31.0


async def test_import_zeroes_a_block_that_is_no_longer_reported(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A stored block that turns null is rewritten as zero to keep sums continuous."""
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to(MONDAY_AFTERNOON)
    gateway = _gateway()
    identifier = statistic_id(
        DaikinOnectaDevice(gateway),
        _heating_point(gateway),
        "consumption",
        "electrical",
        "heating",
    )
    await _async_setup_fixture(
        hass, config_entry, "altherma3m", gateway_devices=[gateway]
    )
    await hass.async_block_till_done()

    later = _gateway(updated_at=MONDAY_AFTERNOON + timedelta(hours=1))
    # Sunday's first block (1 kWh) is no longer reported.
    day = [None, 1, 1, 1, 1, 1, 0, 0, 1, 1, 1, 1, 0, 1, 1, 1, 1, 0, 0, *[None] * 5]
    _set_heating_series(later, day, [13, 10, 8, 5, 4, 11, 10, 4, *[None] * 6])
    freezer.move_to(MONDAY_AFTERNOON + timedelta(hours=1))
    with patch(
        "custom_components.daikin_onecta.coordinator.OnectaClient.get_gateway_devices",
        return_value=[later],
    ):
        await config_entry.runtime_data.async_refresh()
        await hass.async_block_till_done()

    rows = await _async_statistic_rows(hass, identifier)
    assert len(rows) == 38
    assert rows[0:2] == [
        (datetime(2026, 11, 28, 23, tzinfo=dt_util.UTC), 0.0, 0.0),
        (datetime(2026, 11, 29, 0, tzinfo=dt_util.UTC), 0.0, 0.0),
    ]
    assert rows[3][2] == 1.0
    assert rows[-1][2] == 13.0
    assert [row[2] for row in rows] == sorted(row[2] for row in rows)


async def _async_setup_and_refresh(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    day: list[Any],
) -> str:
    """Import Monday's fixture, then refresh at once with another day array."""
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to(MONDAY_AFTERNOON)
    gateway = _gateway()
    identifier = statistic_id(
        DaikinOnectaDevice(gateway),
        _heating_point(gateway),
        "consumption",
        "electrical",
        "heating",
    )
    await _async_setup_fixture(
        hass, config_entry, "altherma3m", gateway_devices=[gateway]
    )
    await hass.async_block_till_done()

    later = _gateway(updated_at=MONDAY_AFTERNOON + timedelta(hours=1))
    _set_heating_series(later, day, [13, 10, 8, 5, 4, 11, 10, 4, *[None] * 6])
    freezer.move_to(MONDAY_AFTERNOON + timedelta(hours=1))
    # The rows just written may still be in the recorder queue, so the second
    # import must not depend on reading them back.
    with (
        patch(
            "custom_components.daikin_onecta.coordinator.OnectaClient.get_gateway_devices",
            return_value=[later],
        ),
        patch(
            "custom_components.daikin_onecta.statistics._stored_window",
            side_effect=AssertionError("read the recorder after a write"),
        ),
    ):
        await config_entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    return identifier


async def test_import_does_not_read_back_its_own_writes(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A rewrite right after a write uses the rows kept in memory."""
    day = [None, 1, 1, 1, 1, 1, 0, 0, 1, 1, 1, 1, 0, 1, 1, 1, 1, 0, 0, *[None] * 5]
    identifier = await _async_setup_and_refresh(hass, config_entry, freezer, day)

    rows = await _async_statistic_rows(hass, identifier)
    assert rows[0] == (datetime(2026, 11, 28, 23, tzinfo=dt_util.UTC), 0.0, 0.0)
    assert rows[-1][2] == 13.0


async def test_import_zeroes_all_blocks_of_an_empty_window(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """When every block turns null, the stored blocks are rewritten as zero."""
    identifier = await _async_setup_and_refresh(
        hass, config_entry, freezer, [None] * 24
    )

    rows = await _async_statistic_rows(hass, identifier)
    assert len(rows) == 38
    assert {(state, total) for _, state, total in rows} == {(0.0, 0.0)}


@pytest.mark.parametrize(
    ("now", "day", "week", "expected_rows", "expected_sum"),
    [
        pytest.param(
            TUESDAY_MORNING, TUESDAY_DAY, TUESDAY_WEEK, 58, 28.0, id="rows_in_window"
        ),
        pytest.param(
            datetime(2026, 12, 3, 10, 0, tzinfo=AMSTERDAM),
            [1] * 17 + [None] * 7,
            [0] * 7 + [1, 1, 12, 5] + [None] * 3,
            2 * (19 + 17),
            31.0,
            id="after_a_gap",
        ),
    ],
)
async def test_import_after_restart_reads_the_recorder(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    now: datetime,
    day: list[Any],
    week: list[Any],
    expected_rows: int,
    expected_sum: float,
) -> None:
    """A new importer continues from the rows the recorder has stored."""
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to(MONDAY_AFTERNOON)
    gateway = _gateway()
    identifier = statistic_id(
        DaikinOnectaDevice(gateway),
        _heating_point(gateway),
        "consumption",
        "electrical",
        "heating",
    )
    await _async_setup_fixture(
        hass, config_entry, "altherma3m", gateway_devices=[gateway]
    )
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)

    later = _gateway(updated_at=now)
    _set_heating_series(later, day, week)
    freezer.move_to(now)
    with (
        patch(
            "homeassistant.helpers.config_entry_oauth2_flow."
            "async_get_config_entry_implementation",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.daikin_onecta.coordinator.OnectaClient.get_gateway_devices",
            return_value=[later],
        ),
    ):
        assert await hass.config_entries.async_reload(config_entry.entry_id)
        await hass.async_block_till_done()

    rows = await _async_statistic_rows(hass, identifier)
    assert len(rows) == expected_rows
    assert rows[-1][2] == expected_sum
    assert [row[2] for row in rows] == sorted(row[2] for row in rows)
