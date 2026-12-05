<!-- Copied from the Daikin ONECTA Cloud API developer portal, https://developer.cloud.daikineurope.com/docs/84e709f1-9d33-47e1-a93c-7f5cb8b8f12b/supported_features,
     saved on 2026-10-01 and converted to Markdown. Content © Daikin Europe N.V. -->

# Domestic Hot Water features

Features of the Altherma Domestic Hot Water Tank are part of the `domesticHotWaterTank` management point.

## 1. Device Control

### On/Off

**Characteristic name:** `onOffMode`

**Description:** The `onOffMode` characteristic allows you to turn a device on or off by setting its value to `on` or `off` respectively.

### Operation mode

**Characteristic name:** `operationMode`

**Description:** The operation mode is the mode in which your domestic hot water tank is currently operating.

Possible values for this characteristic are:

- **heating:** The system heats up a room to the temperature setpoint.
- **standby:** The system is in standby mode. This operation mode is only applicable for the domestic hot water tank of an Altherma gas condensing boiler (D2CND).

### Temperature setpoint

**Characteristic name:** `temperatureControl`

**Paths:**

- `/operationModes/{operationMode}/setpoints/domesticHotWaterTemperature`

**Description:** The temperature setpoint can be changed for each operation mode supported by your device. Each attribute has metadata to indicate the unit of the value, the range for valid setpoints and the step value that indicates by how much the value can increase or decrease.

Depending on the device type, different attributes are possible:

- **domesticHotWaterTemperature:** The desired temperature of the domestic hot water. This value depends on the domestic hot water heat up mode.

```json
"temperatureControl": {
  "settable": false,
  "value": {
    "operationModes": {
      "heating": {
        "setpoints": {
          "domesticHotWaterTemperature": {
            "settable": true,
            "value": 20,
            "unit": "°C",
            "stepValue": 0.5,
            "minValue": 30,
            "maxValue": 60
          }
        }
      }
    }
  }
}
```

**_Warning:_** Not all devices contain the `unit` metaData. If this data is not present, the temperature is measured in units of °C.

### Powerful mode

**Characteristic name:** `powerfulMode`

**Description:** Powerful mode of an Daikin Altherma or Daikin multi+ Heat Pump comes in handy when the domestic hot water tank needs to be immediately (and quickly) need to be heated up. Powerful mode can be set to `on` or `off`. Please note that using powerful mode can lead to a high (peak) power usage as the electrical booster heater can be utilized too.

### Holiday mode

**Characteristic name:** `holidayMode`

**Description:** The holidayMode object describes how the unit behaves regarding holidayMode. It tells you if the unit supports holidayMode ( `enabled: true`) and what the start and stop date are ( `startDate`, `stopDate`).

Some older Daikin units don't store their start- and stopDate. In that case and when holidayMode is disabled ( `enabled: false`), the start and stop date is filled in with a default value. The API will check if the startDate is before the stopDate. If that is not the case, your request will be invalid. The start- and stopDate are stored as days. Hours and minutes are not captured by the unit.

### Schedule

The majority of Daikin equipment supports schedule functionality through their management points. A managementPoint can support 1 of the 2 types of schedules:

- Action-based schedule
  - The user specifies a start time when a specific setting starts execution.
- Block-based schedule
  - The user specifies a start and stop time (defining a block) when a specified setting should be executed. Otherwise, a default setting is executed.

The type of schedules is exclusive within a management point, but not between different management points. E.g. an Altherma heat pump could have a block-based schedule for climate control and an action-based schedule for the domestic hot water tank.

#### Action-based Schedules

**Characteristic name:** `schedule`

**Description:** You can read and configure the action based schedule of your Domestic Hot Water tank. The current state of the device will also contain the configuration of the schedules. Each schedule contains a name, metadata and actions. The actions object specifies per day at which moment in time which state of the device will get updated.

Please note that the availability of the DHW schedule is linked to the `heatupMode` configuration.

See climate control chapter for more information on how to control the action schedule.

#### Block-based schedules

**Characteristic name:** `blockScheduleV2`

**Description:** You can read and change the current block based schedule of your Domestic Hot Water tank. The current state of the device will also contain the configuration of the block schedules. Each block schedule contains a name, metadata, default block temperature and blocks. The blocks object specifies per day during which periods a different temperature should be applied.

Please note that the availability of the DHW schedule is linked to the `heatupMode` configuration.

Check out 'Climate control features' for more information on how to control the block schedule via the `blockScheduleV2` characteristic.

## 2. Sensor Info

### Sensory data

**Characteristic name:** `sensoryData`

**Description:** The values of this characteristic depend highly on the model of your device and contain measurements from the sensors. Each measurement consists of the current value and its unit. It can also contain metadata specifying the minimum, maximum and step value.

Possible values for this characteristic are:

- **tankTemperature:** The temperature of the water in your Domestic Hot Water Tank.

```json
"sensoryData": {
  "settable": false,
  "value": {
    "tankTemperature": {
      "settable": false,
      "unit": "°C",
      "value": 24,
      "stepValue": 1,
      "minValue": -25,
      "maxValue": 50
    }
  }
}
```

### Energy consumption data

**Characteristic name:** `consumptionData`

**Description:** You can consult the energy consumption of your devices. Please note that not all Daikin devices support consumption data through the API, as such it's possible that the consumptionData object is not always present.

```json
"consumptionData": {
  "settable": false,
  "value": {
    "electrical": {
      "unit": "kWh",
      "heating": {
        "d": [ 0, 0, 0, 1, 2, 0, 2, 3, 0, 1, 1, 1, 1, 2, 1, 1, 2, 3, 1, 5, 7, null, null, null ],
        "w": [ 0, 0, 0, 0, 100, 30, 130, 0, 0, 0, 0, 100, null, null ],
        "m": [ 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 264 ]
      }
    }
  }
}
```

There can be `electrical` and `gas` data. There are three arrays of data available. `"d"` contains 24 fields spread over the current day and the day before.

```
d[0] => 00:00-02:00 yesterday
d[1] => 02:00-04:00 yesterday
...
d[22] => 20:00-22:00 today
d[23] => 22:00-24:00 today
```

`"w"` contains 14 fields spread over this week and last week.

```
w[0] => Monday last week
w[1] => Tuesday last week
...
w[12] => Saturday this week
w[13] => Sunday this week
```

`"m"` contains 24 fields spread over this year and last year.

```
m[0] => January last year
m[1] => February last year
...
m[22] => November this year
m[23] => December this year
```

Due to the structure of the data, some fields can be empty ( `null`), which means data is not (yet) available for this timeslot.

Consumption data is expected to be updated every 2 hours, randomized from the startup time of the Daikin device. This means that, for example, data d[0] will be available between 02:00 & 04:00.

## 3. Notifications

### Error code

**Characteristic name:** `errorCode`

**Description:**If the device did not have an error, this value is empty. Otherwise, it contains the code of the error that occurred. An overview of error codes with their descriptions can be found [here](https://my.daikin.eu/content/dam/DASW/supportavdelningen/Felkoder_SM-TS3errorcode_chart.pdf).

### Error State

**Characteristic name:** `isInErrorState`

**Description:** Set to `true` if an error of high severity occurred on the device.

### HolidayMode Active

**Characteristic name:** `isHolidayModeActive`

**Description:**

The boolean characteristic isHolidayModeActive uses the device information to determine if the unit is in holiday mode. isHolidayModeActive will be `true` if holidayMode is enabled and the dates match.

### Installer State

**Characteristic name:** `isInInstallerState`

**Description:** Set to `true` if your Daikin device has been set to installer mode via the user interface of the unit. If the device is in installer mode, it cannot be controlled.

### Emergency State

**Characteristic name:** `isInEmergencyState`

**Description:** Set to `true` if your Daikin device is in emergency operation. When the remote controller does not work due to battery failure or the absence thereof, use the switch on the unit to turn on emergency operation.

### Warning State

**Characteristic name:** `isInWarningState`

**Description:** Set to `true` if an error of low severity occurred on the device.

### PowerfulMode Active

**Characteristic name:** `isPowerfulModeActive:`

**Description:**Set to `true` if powerful mode is active on the device.

## 4. Device configuration

### Custom name

**Characteristic name:** `name`

**Description:** The name a customer can set to identify his Daikin unit in the Onecta application:

### Setpoint mode

**Characteristic name:** `setpointMode`

**Description:** This functionality is for Altherma units only. The setpoint mode determines the desired leaving water or tank temperature. The setpoint mode value can only be set by an installer.

This characteristic can have one of the following values:

- **weatherDependent:** The desired leaving water or tank temperature (also referred to as "setpoint") is determined automatically by the weather-dependent curve configured by the installer. This curve defines how much the temperature must be at different outdoor temperatures. Depending on the configuration set by the installer, the offset of the weather-dependent curve can be adjusted via the `temperatureControl` characteristic with path `operationModes/{operationMode}/setpoints/leavingWaterOffset`.
- **fixed:** The desired leaving water or tank temperature is determined by a fixed value. Depending on the configuration set by the installer, the fixed leaving water setpoint can be adjusted via the `temperatureControl` characteristic with path `operationModes/{operationMode}/setpoints/leavingWaterTemperature`.
- **weatherDependentHeatingFixedCooling:** The setpoint of the leaving water temperature is determined by the weather-dependent curve when the unit is heating. The setpoint of the leaving water temperature is determined by a fixed value when the unit is cooling.

### Domestic hot water heat up mode

**Characteristic name:** `heatupMode`

**Description:** The heatup mode determines the behavior of the Altherma Domestic Hot Water tank. Its value can only be set by an installer. Available values depend on the Altherma model.

This characteristic can have one of the following values:

1. **reheatOnly:** In reheat mode, the tank will maintain a certain temperature and reheat if the temperature drops below a threshold.

```plain
Info : When the DHW tank mode is reheat, the risk for capacity shortage and comfort problem is significant. In case of frequent reheat operation, space heating/cooling function is regularly interrupted.
```

1. **scheduleOnly:** In scheduled mode , the tank will only heat up on dedicated (scheduled) times.

- Initially, the DHW tank temperature is the same as the temperature of the domestic water entering the DHW tank (example: 15°C).
- At 00:00 the DHW tank is programmed to heat up the water to a preset value (example: Comfort = 60°C).
- During the morning, you consume hot water and the DHW tank temperature decreases.
- At 14:00 the DHW tank is programmed to heat up the water to a preset value (example: Eco = 50°C). Hot water is available again.
- During the afternoon and evening, you consume hot water again and the DHW tank temperature decreases again.
- At 00:00 the next day, the cycle repeats.

1. **reheatSchedule:** In scheduled + reheat mode, the domestic hot water control is the same as in scheduled mode. However, when the DHW tank temperature drops below a preset value (=reheat tank temperature – hysteresis value; example: 35°C), the DHW tank heats up until it reaches the reheat set point (example: 45°C). This ensures that a minimum amount of hot water is available at all times.

1. **scheduledReheat:**In scheduled reheat mode the storage tank set temperature varies according to the schedule. When the tank temperature drops below the set temperature minus the heat pump ON hysteresis temperature, the tank heats up to the reheat temperature.

- At 14:00 the DHW schedule is programmed to heat up the tank to 60°C.
- At 21:00 the DHW schedule is programmed to heat up the tank to 50°C. This value is valid until 14:00 the next day.
- With the higher set temperature, in the afternoon and evening more hot water is available.
- During the morning, you consume hot water and the storage tank temperature decreases.
- When the tank temperature drops below a preset value (=set temperature – hysteresis value; example 40°C), the tank is heated up to 50°C.
- During the afternoon and evening, you consume hot water again and the DHW tank temperature decreases again.
- When the tank temperature drops below a preset value (=set temperature – hysteresis value; example 50°C), the tank is heated up to 60°C.
