# Daikin Onecta integration

Home Assistant custom integration for the Daikin ONECTA cloud. The API client
and data models live in the separate
[`daikin-onecta`](https://github.com/jwillemsen/daikin-onecta) library; the
version is pinned in `custom_components/daikin_onecta/manifest.json` and
`requirements_dev.txt`.

## Daikin API documentation

`docs/onecta-api/` holds Markdown copies of Daikin's developer portal pages;
start with `docs/onecta-api/README.md`. Check them before relying on how a
characteristic, energy array or management point behaves. Points that matter
for this integration:

- Gateway fields `_id`, `type`, `timestamp` and `embeddedId` are deprecated.
- `consumptionData` `d` is 12 two-hour blocks of yesterday then 12 of today,
  `w` is last week then this week (Monday first), `m` is last year then this
  year. `null` means not (yet) available. Blocks are published every two
  hours, randomized per device, so a block can arrive up to two hours after it
  ends.
- The gateway's `timeZone` uses the tz database format.
- `controlMode` and `setpointMode` decide which temperature setpoints exist
  and are settable.

The portal does not always match what units return. Treat the fixtures in
`tests/fixtures/` as the source of truth for real responses.
