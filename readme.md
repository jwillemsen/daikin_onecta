[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=jwillemsen&repository=daikin_onecta)

[![Sponsor](https://img.shields.io/static/v1?label=Sponsor&message=%E2%9D%A4&logo=GitHub&color=%23fe8e86&style=for-the-badge)](https://github.com/sponsors/jwillemsen)
[![BuyMeCoffee](https://img.shields.io/badge/buy%20me%20a%20coffee-donate-yellow.svg?style=for-the-badge)](https://www.buymeacoffee.com/jwillemsen)
[![Releases](https://img.shields.io/github/release/jwillemsen/daikin_onecta/all.svg?style=for-the-badge)](https://github.com/jwillemsen/daikin_onecta/releases)
[![Maintainer](https://img.shields.io/badge/MAINTAINER-%40jwillemsen-green?style=for-the-badge)](https://github.com/jwillemsen)
[![Coverage](https://img.shields.io/codecov/c/github/jwillemsen/daikin_onecta?style=for-the-badge)](https://codecov.io/gh/jwillemsen/daikin_onecta)

# Daikin Onecta

Home Assistant Integration for Daikin devices using the Daikin Onecta API.

# Prerequisites

Visit https://developer.cloud.daikineurope.com and sign up for a developer account. Use the same login method and email address as you use with the Onecta app. Using a different login method and/or email address will result in no devices shown in Home Assistant.

> [!IMPORTANT]
> In order to use this integration you need to create an account on the Daikin Developer Portal at https://developer.cloud.daikineurope.com/login. The status of the Daikin Cloud can be found online at https://daikincloudsolutions.statuspage.io.

> [!WARNING]
> Sharing, selling, or distribution access and refresh tokens is strictly prohibited according to the Daikin developer terms of use. Sharing them could case serious issues for you as user!

<!---
# Installation using HACS:

Install with [HACS](https://hacs.xyz): Search for "Daikin Onecta" in the default repository,
-->

# Installation

When using [HACS](https://hacs.xyz/), select `HACS`, search for the `daikin_onecta` integration, select it, and press the `Download` button to install to download the integration. Now continue the installation as described at [Using config flow](https://github.com/jwillemsen/daikin_onecta/blob/master/readme.md#using-config-flow)

You can install the code manually by copying the `daikin_onecta` folder and all of its contents into your Home Assistant's `custom_components` folder. This is often located inside of your `/config` folder. If you are running Hass.io, use SAMBA to copy the folder over. If you are running Home Assistant Supervised, the `custom_components` folder might be located at `/usr/share/hassio/homeassistant`. It is possible that your `custom_components` folder does not exist. If that is the case, create the folder in the proper location, and then copy the `daikin_onecta` folder and all of its contents inside the newly created `custom_components` folder. Then you have to restart Home Assistant for the component to be loaded properly.

# Using config flow

First create an account at https://developer.cloud.daikineurope.com, after that create an application at the Daikin Developer website, see the Getting started page at the Daikin Developer portal for more information. As `redirect uri` always first use `https://my.home-assistant.io/redirect/oauth`. Copy and save the provided client id and secret, you need to enter these in the next step.

When you want to setup with a single Daikin Onecta account you can use [My Home Assistant](https://my.home-assistant.io/redirect/config_flow_start/?domain=daikin_onecta) or manually go within Home Assistant to Settings - Devices & Services and pressing the `ADD INTEGRATION` button to add a new Integration, select `Daikin Onecta` in the drop-down menu or use . In the `Add credentials` form enter a user-defined name (for example `daikin_onecta`), and enter the `OAuth Client ID` and `OAuth Client Secret` as you obtained from the Daikin website, and finish by pressing the `ADD` button. When you want to setup a second or more Daikin Onecta accounts follow these [steps](https://www.home-assistant.io/integrations/application_credentials/#manual-setup) to first add the additional credentials, and after that setup the integration using [My Home Assistant](https://my.home-assistant.io/redirect/config_flow_start/?domain=daikin_onecta).

You will be redirected to the Daikin website where you have to authorize the application. First check the checkbox in the permission form that you give this 3rd party integration information and control for your devices, after that select the `I agree` button to give the application permissions, after that you will be redirected back to the `redirect uri` as you provided as part of the application on the Daikin website, there you have to link Home Assistant by pressing the `Link account` button. In case the provided instance URL is not correct you can edit it by pressing the pencil behind the URL. When you have pressed `Link account` the integration will be added and the Daikin devices connected to your Daikin cloud account should now be visible within Home Assistant.

Only when the redirect back to your Home Assistant doesn't work first try to install/enable [My Home Assistant](https://www.home-assistant.io/integrations/my/). When that also doesn't work you can try `<HOME_ASSISTANT_URL>/auth/external/callback` as the redirect URI instead. The `<HOME_ASSISTANT_URL>` must exactly match the base URL you use to access Home Assistant, including the scheme (`http` or `https`) and only including a port when your Home Assistant instance is actually served on that port. For example, use `http://homeassistant.local/auth/external/callback` when you access Home Assistant as `http://homeassistant.local`, or `http://192.168.0.2:8123/auth/external/callback` when you access it as `http://192.168.0.2:8123`.

This integration supports the following configuration settings to reduce the amount of polling to Daikin

- High frequency period update interval (minutes)
- Low frequency period update interval (minutes)
- High frequency period start time
- Low frequency period start time
- Number of seconds that a data refresh is ignored after a command

The option `Expose HomeKit compatible fan speed aliases` shows the fan modes of
climate entities under names that HomeKit understands: `low` for `quiet`, and
`middle`, `medium` and `high` for the fixed speeds 2, 3 and 5. Only speeds that
the unit supports get an alias. The option is off by default.

Current poll limits can be found under [system health](https://my.home-assistant.io/redirect/system_health).

# Version 6

Version 6 brings the complete Daikin Onecta implementation prepared for Home
Assistant Core to this custom integration. It adds automatic discovery of all
supported management-point capabilities across climate, fan, water heater,
number, select, sensor, binary sensor, switch, and update platforms. It also
includes account diagnostics, system health, holiday-date support, raw schedule
import/export actions, dynamic device discovery, and registry migrations from
earlier custom releases.

The custom integration intentionally retains two features that are not part of
the proposed Core integration:

- an account refresh button that safely respects Daikin Retry-After and
  post-write cooldown deadlines;
- configurable high- and low-frequency polling periods, their start times, and
  the post-write cooldown. The defaults keep scheduled polling within about
  55% of Daikin's daily quota. Intervals you configure are used as they are;
  shorter ones can use up the quota.

Version 6 requires Home Assistant 2026.12 or newer and uses
`daikin-onecta==0.7.11`.

## Upgrading from version 5

Version 6 migrates existing account, gateway, management-point, and entity
registry entries where possible. Because entities now follow Home Assistant's
platform and naming conventions, review automations and dashboards for these
intentional changes after upgrading:

- Econo mode on climate devices is now the climate entity's `eco` preset
  instead of a separate switch. Select the `none` preset to disable it.
- Powerful mode and power on climate devices are no longer separate sensors.
  Powerful mode is the climate entity's `boost` preset, while power is
  controlled through its HVAC mode.
- Swing states use Home Assistant's `off` and `on` values instead of Daikin's
  `stop` and `swing` values. Devices with fixed louvre control expose their
  supported numbered positions instead of `fixed`. A unit only has an `off`
  option when Daikin offers `stop` for it.
- Air purifier presets use snake_case, for example `anti_pollen` instead of
  `antiPollen`. The `manualFan` preset is removed: use the `fan.set_percentage`
  action instead, which selects manual mode. The air purification mode sensor is
  removed for devices that have an air purifier fan entity.
- There is one refresh button and one sensor for the remaining daily calls per
  account instead of per gateway. The refresh button raises an error when the
  refresh fails or has to wait, for example after a command or because of
  Daikin's Retry-After.
- Schedules that Daikin calls `undefined` are listed by their ID, and schedules
  with the same name as `name (id)`. Update automations that select them.
- Mode sensors are translated enum sensors. Native camelCase values such as
  `weatherDependentHeatingFixedCooling` therefore become snake_case states
  such as `weather_dependent_heating_fixed_cooling`.
- Each climate zone has one climate entity; see
  [Climate zones and leaving-water targets](#climate-zones-and-leaving-water-targets).
  The leaving-water offset is a temperature-delta number.
- Climate entities for calculated setpoints, such as the calculated
  leaving-water temperature, are replaced by sensors. Water heater entities
  without any power or temperature control are removed.
- The dry keep setting is a binary sensor instead of a sensor.
- Humidification mode is no longer reported as `dry`. The climate entity's state
  is `unknown` while the device is humidifying, and the mode can't be selected
  from Home Assistant.
- Setting a water heater's temperature while it is off now raises an error
  instead of being silently ignored. In automations that do this, turn the water
  heater on first or pass an operation mode in the same action.
- The separate `Gateway` device, and the `ClimateControl` device of gateways with
  a single climate zone, are merged into the main gateway device. Their entities
  and labels are kept, and their area is used when the gateway has none. Update
  automations that refer to the old devices.
- Firmware versions are device metadata. An update entity is created only when
  Daikin actually offers firmware-update capability for that management point.
- Polling intervals can be changed in the integration options. The defaults
  keep scheduled polling within about 55% of the daily API-call quota, leaving
  the rest for commands. Configured intervals are used as they are, so shorter
  ones can use up the quota. After a successful poll, the first connection
  failure brings the next poll forward to one minute if the normal interval is
  longer and the reported quota allows it. A second failure resumes the normal
  interval. Daikin’s Retry-After takes precedence when rate limited.
- Version 5's rate-limit repair issues are no longer created. Current quota,
  remaining calls, Retry-After, and reset information remain available through
  System Health. The account device also has disabled-by-default diagnostic
  sensors for the remaining daily calls and for the time Daikin allows cloud
  requests again after a rate limit (Retry-After).

When Daikin gives a gateway a new ID, for example after adding it to the account
again, its devices and entities are kept, provided that the gateway reports a MAC
address. The integration reloads itself once to do this.

The first successful polls after upgrading also remove obsolete version 5
registry entries for gateways that are present. Gateways that are temporarily
offline remain queued for cleanup until they return, so their entities are not
removed based on incomplete cloud data.

Every removed climate entity that was enabled gets a notice under **Settings →
Repairs**, even if Home Assistant finds no references to it. The notice explains
what replaces the entity. For other removed entities, a notice appears only if
the entity was enabled and Home Assistant finds an automation or script that
references it.

The notice lists the automations and scripts Home Assistant can identify,
including device actions whose entity ID Home Assistant resolved during
validation. After upgrading, also check dashboards, templates such as
`{{ states('water_heater.…') }}`, and device actions that do not appear in the
list.

HVAC mode and on/off are on the zone's climate entity; enable it when it is
disabled. A removed target that can still be changed, such as the leaving-water
offset, is a number entity of the same device, set with `number.set_value`. The
zone's climate entity controls the zone's own target, so you can't simply give
it the entity ID of the removed one: a `climate.set_temperature` action written
for the offset would then change a different setpoint. Update those automations
and scripts instead.

## Climate zones and leaving-water targets

A Daikin climate zone, such as the main zone of an Altherma, can advertise more
than one target: the room temperature, the leaving-water temperature, and the
leaving-water offset. The zone has one climate entity, so its HVAC mode, power
and presets are offered once. Its target is the first of these that the zone
advertises:

1. the room temperature;
2. the leaving-water temperature;
3. the leaving-water offset. Its climate entity then has the HVAC mode, power
   and presets, but no target temperature, because an offset is not a
   temperature.

The other writable targets of the zone are number entities on the same device:

- **Leaving water offset**: the adjustment of the weather-dependent curve, for
  example while heating with a weather-dependent setpoint mode.
- **Leaving water temperature**: the absolute water temperature, for example
  while cooling with a fixed setpoint mode, when the climate entity uses the
  room temperature.

A number is unavailable when the current operation mode has no such writable
target. The targets Daikin advertises depend on the control mode and setpoint
mode set on the unit. When the installer changes them, the climate entity of
the new target becomes available and the previous one unavailable.

Versions 6.0.0 and 6.0.1 created a climate entity for every target of a zone.
Later versions remove the extra ones once, for example
`climate.<device>_leaving_water_temperature` of a room-controlled Altherma.
Update automations to use the climate entity of the zone or the new number.

# Actions

All actions target climate entities of this integration. The schedule data
actions also target the water heater entity of a domestic hot water tank and
the fan entity of an air purifier.

- `daikin_onecta.set_holiday_period` enables holiday mode from `start_date` up to
  and including `end_date`. The device must support holiday mode.
- `daikin_onecta.get_schedule_data` returns the schedules of a climate zone,
  domestic hot water tank or air purifier as Daikin provides them, grouped by
  operation mode.
- `daikin_onecta.set_schedule_data` replaces schedules with `schedules`, an edited
  copy of what `get_schedule_data` returned for that entity. Daikin replaces all
  schedules of an operation mode at once, so pass every schedule of each
  operation mode that you change. Schedules that Daikin marks as read-only
  (`meta.isReadOnly`) must be passed unchanged. When the device lists the action
  types of an operation mode (`meta.actionTypes`), each action may only set
  those; otherwise Daikin checks the actions. Every target is checked before
  anything is written, but the modes and targets are then written one after
  another: when a write fails, the earlier writes stay in place.
- `daikin_onecta.set_operation_mode` sets the operation mode of a climate zone,
  for example `heating`, `cooling` or `fan_only`, without switching it on or off.
  The values are the states of the `Operation mode` sensor, and the device must
  advertise the mode as settable. On units that are switched off through their
  operation mode, the action cannot select or leave that off mode; use the
  climate entity for that.

```yaml
action: daikin_onecta.set_holiday_period
target:
  entity_id: climate.living_room
data:
  start_date: "2026-12-20"
  end_date: "2027-01-03"
```

## Setting the operation mode of a unit that is off

All indoor units on a multi-split outdoor unit must use the same operation mode.
A unit that is off keeps the mode it last used, which the `Operation mode` sensor
shows. Setting an active HVAC mode with `climate.set_hvac_mode` also switches an
off unit on, so use `daikin_onecta.set_operation_mode` to change the mode of a
unit that should stay off:

```yaml
action: daikin_onecta.set_operation_mode
target:
  entity_id: climate.bedroom
data:
  operation_mode: cooling
```

This is an action and not a select entity on purpose. The operation mode is the
HVAC mode of the climate entity, and Home Assistant does not allow an integration
to offer the same control through a second entity. Two entities for one setting
would also show conflicting choices for a unit that is on. The action only adds
what the climate entity cannot express: changing the mode while keeping the power
state.

# Removing the integration

1. Go to [Daikin Onecta integration](https://my.home-assistant.io/redirect/integration/?domain=daikin_onecta), press the three dots next to the account and select `Delete`.
2. Remove the client id and secret under [Application Credentials](https://www.home-assistant.io/integrations/application_credentials/) if you no longer use them.
3. Remove `Daikin Onecta` in HACS, or delete the `custom_components/daikin_onecta` folder when you installed it manually.
4. Restart Home Assistant.

# Reinstall

When you try to reinstall this integration check if you don't have an old client id and secret configured within Home Assistant, see [Application Credentials](https://www.home-assistant.io/integrations/application_credentials/) for more information.

# Error, warning and caution sensors

The `Is in error state`, `Is in warning state` and `Is in caution state` binary sensors only tell you that the unit signalled a problem; they don't tell you what the problem is. The code behind it, if the unit reports one, is in the separate `Error code` sensor of the same management point, so the `Error code` sensor of the outdoor unit device goes with the binary sensors of that device. For gateways with a single climate zone, the ones of the climate control are on the gateway device itself. These are diagnostic entities and are enabled by default.

So when one of the problem binary sensors turns on, read the `Error code` sensor next to it to find out why. This integration passes that code on exactly as the Daikin cloud API returns it and does not interpret it. What a code means depends on your unit, so look it up in the documentation of your unit.

Keep in mind that a unit can clear the code by itself. An automation that reacts to a problem binary sensor may find that the `Error code` sensor has already gone back to the value it shows when there is no error by the time the automation reads it.

# Energy statistics

Daikin reports energy in two-hour blocks of the installation's local day. It publishes the 22:00-24:00 block only after its own day rollover, some time after midnight. The daily energy sensors therefore never count that block, and the weekly, monthly and yearly sensors book it on the next day.

The integration also imports these blocks as long-term statistics, one statistic per management point, operation mode and energy source, for example `Altherma climateControlMainZone heating electrical consumption`. Every update rewrites yesterday and today, so a late block ends up in its own hour of its own day. Pick these statistics, and not the energy sensors, in the [energy dashboard](https://my.home-assistant.io/redirect/config_energy/) to get correct daily totals.

Some things to know:

- Daikin doesn't report how a block is spread over its two hours, so each block is split evenly over them. On the days the clocks change, the block around the change covers one or three hours and is split over those. The daily totals are exactly Daikin's.
- Daikin rounds most blocks to whole kWh. When a device used most of a block's energy in one of its hours, the energy dashboard can still show some over-reported consumption against the house meter for that hour.
- Between midnight and 03:00 local time the import waits until Daikin's day rollover has settled, so the blocks of those hours show up a bit later.
- Only yesterday and today are available from Daikin. When Home Assistant doesn't run for more than a day, the blocks of the days in between are missing.
- The time zone of the gateway is used when Daikin reports it, otherwise the time zone of Home Assistant.
- Nothing is imported for a gateway that is offline, or from which the Daikin cloud didn't receive data today.

# Enable debug logging

To enable debug logging go to [Daikin Onecta integration](https://my.home-assistant.io/redirect/integration/?domain=daikin_onecta), press the three dots in the upper right corner and select `Enable debug logging`.

# Setting the log level

If you'd like to see more granular logs, to investigate the communication or for other debugging purposes, you can set the log level in the Home Assistant config. The following lines can be added to set the overall log level for the component and the oauth2 helper which this integration uses:

```
logger:
  logs:
    custom_components.daikin_onecta: debug
    homeassistant.helpers.config_entry_oauth2_flow: debug
```

If you only want to change log level on a per module basis, you can do that as well, for example if you only want debug logs for the climate:

```
logger:
  logs:
    custom_components.daikin_onecta.climate: debug
```

# 🌐 Translations

You can help translate this integration into your own language! The translations are in
[`custom_components/daikin_onecta/translations`](custom_components/daikin_onecta/translations),
one JSON file per language. `en.json` is the source; keep the keys and the `{placeholders}`
of a string the same in your language.

To add or improve a language, edit or add `<language>.json` and open a pull request.

_A huge thank you to all community members helping to make this integration accessible to everyone!_

# Thanks to:

This code is based on [@rospogrigio](https://github.com/rospogrigio) and [@speleolontra](https://github.com/speleolontra) work which is based on [@Apollon77](https://github.com/Apollon77) work.
