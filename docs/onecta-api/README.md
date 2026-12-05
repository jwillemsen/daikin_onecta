# Daikin ONECTA Cloud API documentation

Markdown copies of the Daikin ONECTA Cloud API developer portal pages, saved on
2026-10-01. The originals are on the
[Daikin developer portal](https://developer.cloud.daikineurope.com/docs/84e709f1-9d33-47e1-a93c-7f5cb8b8f12b).
The content is © Daikin Europe N.V.; it is kept here as a reference for
developing this integration.
The text is copied as published, including Daikin's own typos.

| File                                                     | Covers                                                                                                                     |
| -------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| [general-concepts.md](general-concepts.md)               | Sites, gateway devices, management points, characteristics and how to PATCH simple and object characteristics              |
| [device-info.md](device-info.md)                         | `isCloudConnectionUp`, `id`, `deviceModel` values and the deprecated gateway fields                                        |
| [gateway.md](gateway.md)                                 | `gateway` management point: errors, IP/MAC, model, firmware, `timeZone`, remote firmware update                            |
| [climate-control.md](climate-control.md)                 | `climateControl`: on/off, operation modes, setpoints, fan, schedules, sensory data, energy data, control and setpoint mode |
| [domestic-hot-water-tank.md](domestic-hot-water-tank.md) | `domesticHotWaterTank`: on/off, setpoint, powerful mode, schedules, sensory and energy data                                |
| [indoor-unit.md](indoor-unit.md)                         | `indoorUnit` and `indoorUnitHydro`: model, software version, serial number                                                 |
| [outdoor-unit.md](outdoor-unit.md)                       | `outdoorUnit`: error, warning and caution states, model, software version                                                  |
| [user-interface.md](user-interface.md)                   | `userInterface`: firmware update, model, software version, SGTIN                                                           |

The portal documents what Daikin intends; real units do not always match it.
The fixtures in `tests/fixtures/` show what the cloud actually returns, for
example room AC units that fill future energy blocks with `0` instead of
`null`, or `lastUpdateReceived`, which the portal does not mention.
