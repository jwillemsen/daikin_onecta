<!-- Copied from the Daikin ONECTA Cloud API developer portal, https://developer.cloud.daikineurope.com/docs/84e709f1-9d33-47e1-a93c-7f5cb8b8f12b/supported_features,
     saved on 2026-10-01 and converted to Markdown. Content © Daikin Europe N.V. -->

# Climate Control features

Features of Altherma Space Heating, Air-to-air Heat Pumps or Air Purifiers to control and monitor the climate are part of the `climateControl` management point.

## 1. Device Control

### On/Off

**Characteristic name:** `onOffMode`

**Description:** The `onOffMode` characteristic allows you to turn a device on or off by setting its value to `on` or `off` respectively.

### Operation mode

**Characteristic name:** `operationMode`

**Description:** The operation mode is the mode in which your Altherma space heating or air-to-air heat pump indoor unit is currently operating.

Possible values for this characteristic are:

- **auto:** The system cools down or heats up a room to the temperature setpoint. It automatically switches between cooling and heating if necessary.
- **heating:** The system heats up a room to the temperature setpoint.
- **cooling:** The system cools down a room to the temperature setpoint.
- **fanOnly:** The system only controls the fan (fan speed and fan direction). During this operation you cannot set the temperature.
- **dry:** The system decreases the humidity in the room. During this operation you cannot set the temperature.
- **heatingDay:** The system heats up a room to the daytime temperature setpoint. This operation mode is only applicable for the Altherma gas condensing boiler (D2CND).
- **heatingNight:** The system heats up a room to the night-time temperature setpoint. This operation mode is only applicable for the Altherma gas condensing boiler (D2CND).
- **humidification** The system controls the humidity as configured by the user via the infrared remote control. This might result in the unit performing `Dry cooling`, `Sarara dry`, `Humid heating` or `Ururu humidifying`. This intermediate information is currently not available on the API. The humidity setting cannot be set with the API.

The values that your device support can depend on the model and gateway.

### Temperature setpoints

**Characteristic name:** `temperatureControl`

**Paths:**

- `/operationModes/{operationMode}/setpoints/roomTemperature`
- `/operationModes/{operationMode}/setpoints/leavingWaterTemperature`
- `/operationModes/{operationMode}/setpoints/leavingWaterOffset`

**Description:** The temperature setpoint can be changed for each operation mode supported by your device. Each attribute has metadata to indicate the unit of the value, the range for valid setpoints and the step value that indicates by how much the value can increase or decrease.

Depending on the device type, different attributes are possible:

- **roomTemperature:** The desired temperature in the room. This value can manually be set by the user.
- **leavingWaterTemperature:** The desired temperature of the water leaving from the Altherma heat pump. The value is preconfigured by the installer if the setpoint mode is set to `fixed`. It can be adjusted when a user wants to achieve a higher or lower room temperature. For example, if the user desires a higher room temperature and the heat pump doesn't reach the temperature, increase the leaving water temperature. If the room heats up too fast, reduce the leaving water temperature to be more energy efficient.
- **leavingWaterOffset:** The leaving water offset shifts the weather-dependent curve up or down. The value is preconfigured by the installer if the setpoint mode is set to `weatherDependent`. It can be adjusted when a user wants to achieve a higher or lower room temperature. For example, if leaving water temperature is always a bit too cold at different ambient temperatures, shift the offset up to equally increase the leaving water temperature for all ambient temperatures.

```json
"temperatureControl": {
  "settable": false,
  "value": {
    "operationModes": {
      "heating": {
        "setpoints": {
          "roomTemperature": {
            "settable": true,
            "value": 25,
            "unit": "°C",
            "stepValue": 0.5,
            "minValue": 10,
            "maxValue": 31
          }
        }
      }
    }
  }
}
```

**_Note:_** Not all devices contain the `unit` metaData. If this data is not present, the temperature is measured in units of °C.

### Humidity mode

**Characteristic name:** `humidityControl`

**Paths:**

- `/airPurificationModes/{airPurificationMode}/humiditySetting/currentMode`
- `/airPurificationModes/{airPurificationMode}/humiditySetting/modes/humidification`

**Description:** Humidification maintains a comfortable humidity level from the incorporated water tank of the air purifier. The humidity mode depends on the air purification mode. If the air purifier is in "auto" or "moist" mode, the humidity mode will always be "auto". Otherwise, it can either be "off" or "humidification". If the current mode is set to "humidification", one of three settings is possible:

- **low:** The target humidity is around 40%
- **medium:** The target humidity is around 50%
- **high:** The target humidity is between 60% and 70%

The values that your device support can depend on the model and adapter. For more information about these modes, refer to the operation manual of your device. Please note this feature is currently not available for the Ururu Sarara air-to-air heatpump.

```json
"humidityControl": {
  "settable": false,
  "value": {
    "airPurificationModes": {
      "manualFan": {
        "humiditySetting": {
          "currentMode": {
            "settable": false,
            "value": "off",
            "values": [
              "off",
              "humidification"
            ]
          },
          "modes": {
            "humidification": {
              "settable": false,
              "value": "low",
              "values": [
                "low",
                "medium",
                "high"
              ]
            }
          }
        }
      }
    }
  }
}
```

### Air purification mode

**Characteristic name:** `airPurificationMode`

**Description:** The air purification mode is the mode in which your air purifier is currently operating.

Possible values for this characteristic are:

- **auto:** The unit automatically switches between Air Purifying Operation and Humidifying Operation based on the indoor temperature and humidity conditions.
- **manualFan:** The fan setting can be set by the user using the `fanSpeed` characteristic.
- **autoFan:** The fan setting is automatically adjusted according to the degree of air impurity and humidity.
- **econo:** The fan setting automatically switches between "Quiet" and "Low" to save energy.
- **antiPollen:** A gentle air current is created so that pollen can be drawn in and caught before it reaches the floor.
- **circulator:** The air in the room is kept clean and local variations in temperature are suppressed to circulate the air in the room.
- **moist:** Humidity is automatically adjusted to be gentle on the throat and skin.

The values that your device support can depend on the model and adapter. For more information about these modes, refer to the operation manual of your device.

### Fan speed

**Characteristic name:** `fanControl`

**Paths:**

- `operationModes/{operationMode}/fanSpeed/currentMode`
- `operationModes/{operationMode}/fanSpeed/modes/{mode}`

**Description:** You can set the fan speed of your air-to-air heat pump indoor units (indicated by deviceModel `dx23` or `dx4`) and air purifiers. For air-to-air heat pump indoor units, the fan speed can be set per operation mode. For air purifiers, it can only be set when the air purification mode is set to `manualFan`. Setting the `currentMode` attribute will change the current mode of the fan speed. Some modes, such as `fixed` mode, have a more granular configuration with integer values. The value at which such mode is operating can be changed as well.

If your device supports the `quiet` fan speed, also known as "silent operation", you can lower the noise level to just 20 dBA in heating and 19 dBA in cooling mode.

```json
"fanControl": {
  "settable": false,
  "value": {
    "operationModes": {
      "heating": {
        "fanSpeed": {
          "currentMode": {
            "value": "auto",
            "settable": false,
            "values": [
              "auto",
              "quiet",
              "fixed"
            ]
          },
          "modes": {
            "fixed": {
              "value": 1,
              "stepValue": 1,
              "minValue": 1,
              "maxValue": 5,
              "settable": false
            }
          }
        }
      }
    }
  }
}
```

### Fan direction

**Characteristic name:** `fanControl`

**Paths:**

- `operationModes/{operationMode}/fanDirection/horizontal/currentMode`
- `operationModes/{operationMode}/fanDirection/vertical/currentMode`

**Description:** The direction of the fan in your air-to-air heat pump indoor unit can be adjusted to your likings. Both the horizontal and vertical directions are supported.

Currently, the fan direction can be:

- **stop:** Blades stay in a fixed position
- **swing:** Moves the horizontal/vertical blades up and down
- **windNice:** The unit will automatically change the direction of the fan to heat up or cool down the room more effectively

```json
"fanControl": {
  "settable": false,
  "value": {
    "operationModes": {
      "heating": {
        "fanDirection": {
          "horizontal": {
            "currentMode": {
              "value": "stop",
              "settable": false,
              "values": [
                "stop",
                "swing"
              ]
            }
          },
          "vertical": {
            "currentMode": {
              "value": "stop",
              "settable": false,
              "values": [
                "stop",
                "swing",
                "windNice"
              ]
            }
          }
        }
      }
    }
  }
}
```

### Powerful mode

**Characteristic name:** `powerfulMode`

**Description:** Powerful mode of an air-to-air heat pump comes in handy when trying to quickly heat up or cool down a room. Although frequent rapid temperature changes aren’t always desirable, this mode is ideal when you need the room to be ready in a few minutes. Powerful mode can be set to `on` or `off`.

### Holiday mode

**Characteristic name:** `holidayMode`

**Description:** You can update holiday mode of your Daikin device by executing the following API call:

```plain
POST /gateway-devices/{gatewayDeviceId}/management-points/{embeddedId}/holiday-mode
```

The holidayMode object describes how the unit behaves in holiday mode. It tells you if the unit supports holidayMode ( `enabled: true`) and what the start and stop date are ( `startDate`, `endDate`).

- startDate : The date when the holiday mode should be activated. For example: May 1st 2020. Holiday mode starts at the beginning of the day (i.e. 00:00 am, May 1st 2020) for most units. For Altherma 4 units, it starts at noon (i.e. 12:00 pm, May 1st 2020).
- endDate : The last day at which the holiday mode should be still active. For example: May 7th 2020. Holiday mode ends at the end of the day (i.e. 23:59 pm, May 7th 2020) for most units. For Altherma 4 units, it starts at noon (i.e. 12:00 pm, May 7th 2020). The end date does not have to be in the same year as the start date.

The start- and stopDate are stored as days. Hours and minutes are not captured by the unit.

When setting enabled to `true`, please note that:

- `startDate` and `endDate` are required
- `startDate` and `endDate` should be valid formatted dates
- `startDate` should come before `endDate` or `startDate` and `endDate` can be the same
- `startDate` and `endDate` should not be in the past

Otherwise, a `422 Unprocessable entity` error will be returned.

If `startDate` or `endDate` include a timestamp, a `400 Bad request` error will be returned.

When setting enabled to `false`, please note that the parameters `startDate` and `endDate` are not allowed.

### Schedule

The majority of Daikin equipment supports schedule functionality through their management points. A managementPoint can support 1 of the 2 types of schedules:

- Action-based schedule
  - The user specifies a start time when a specific setting starts execution.
- Block-based schedule
  - The user specifies a start and stop time (defining a block) when a specified setting should be executed. Otherwise, a default setting is executed.

The type of schedules is exclusive within a management point, but not between different management points. E.g. an Altherma heat pump could have a block-based schedule for climate control and an action-based schedule for the domestic hot water tank.

#### Current action-based schedule

**Characteristic name:** `schedule`

**Description:** You can change the current schedule of your Daikin device by executing the following API call:

```plain
PUT /gateway-devices/{gatewayDeviceId}/management-points/{embeddedId}/schedule/{mode}/current
```

The `mode` value can be found in the `schedule` object by requesting the state of your device. Possible values are `heating`, `cooling` and `any`. Changing the current schedule is done by providing the `scheduleId` in the request body together with `"enabled":true` or `"enabled":false`.

```json
"schedule":{
  "settable":true,
  "value":{
    "currentMode":{
      "value":"any",
      "settable":true,
      "values":[
        "any"
      ]
    },
    "nextAction":{
      "operationMode": "heating",
      "roomTemperature": 24.5,
      "fanSpeed": {
        "currentMode": "auto"
      },
      "econoMode": "off",
      "startTime": "05:30:00",
      "actionPeriod": "tuesday"
    },
    "modes":{
      "any":{
        "currentSchedule":{
          "value":"0",
            "settable":true,
            "values":[
              "0",
              "1",
              "2"
            ]
        },
        "enabled":{
          "value":true,
          "settable":true
        },
        "meta":{...},
        "schedules":{
          "0":{...},
          "1":{...},
          "2":{...}
        }
      }
    }
  }
}
```

Within the `schedule` object, the following data is available.

##### 1 schedule.currentMode

The current operation mode the schedule is operating on.

```json
"currentMode":{
  "value":"any",
  "settable":true,
  "values":[
    "any"
  ]
}
```

The possible values depends currently strongly on the type of heat pump. For Air-to-Air heat pumps only the value `any` will be available as any operationMode can be scheduled.

```json
"values":[
  "any"
]
```

For Air/Water-to-Water heat pumps, the operationMode of the schedule is fixed to ether `heating` or `cooling`.

```json
"values": [
  "heating",
  "cooling"
]
```

##### 2 schedule.nextAction

When the next action is planned and what the scheduled content is. Not all devices support this feature.

```json
"nextAction":{
  "operationMode": "heating",
  "roomTemperature": 24.5,
  "fanSpeed": {
    "currentMode": "auto"
  },
  "econoMode": "off",
  "startTime": "05:30:00",
  "actionPeriod": "tuesday"
}
```

##### 3 schedule.modes

The schedule per mode, see also `schedule.currentMode`.

```json
"modes": {
  "heating": {...},
  "cooling": {...}
}
```

##### 3.1 schedule.modes.{mode}.currentSchedule

Which schedule is configured to be executed by the device.

```json
"modes":{
  "any":{
    "currentSchedule":{
      "value":"0",
        "settable":true,
        "values":[
          "0",
          "1",
          "2"
        ]
    },
  }
}
```

Please note: The values are of the `string` type. When changing the current schedule, these values are used as the `scheduleId`.

##### 3.2 schedule.modes.{mode}.enabled

Indicates if the schedule is enabled or not.

```json
"modes":{
  "any":{
    "enabled":{
      "value":true,
      "settable":true
    },
  }
}
```

##### 3.3 schedule.modes.{mode}.meta

All the meta data of the schedule functionality for each mode.

```json
"modes":{
  "any":{
    "meta": {
      "minIntervalBetweenActions": "00:10:00",
      "maxSchedules": 3,
      "maxActionsPerActionPeriod": 6,
      "consecutiveActionsAllowed": true,
      "actionTypes": {
          ....
        }
      }
  }
}
```

- `minIntervalBetweenActions`: The allowed interval between two scheduled actions, in the format "HH:MM:SS".
  - Air-to-Air heat pumps: Typically `"00:01:00" (1 minute).
  - Air-to-Water or Water-to-Water heat pumps: Typically `"00:10:00"` (10 minutes). This enables scheduling actions at 10-minute intervals: at xy:O0:00, xy:10:00, xy:20:00, xy:30:00, xy:40:00 or xy:50:00.
- `maxSchedules`: The maximum number of schedules for this mode.
- `maxActionsPerActionPeriod`: The maximum number of actions supported for one actionPeriod (see below).
- `consecutiveActionsAllowed`: Whether it is allowed to schedule the same action one after another.
  - Scheduling 18 degrees at 10 o'clock as a first action, and scheduling 18 degrees at 12 o'clock as a second. When `consecutiveActionsAllowed` is true, this will be allowed, otherwise not.

##### 3.3.1 schedule.modes.{mode}.meta.actionTypes

The `actionTypes` object defines which actions can be scheduled.

For Air-to-Water or Water-to-Water heat pumps, this is typically limited to `roomTemperature`.

```json
"actionTypes": {
"roomTemperature": {
  "settable": false,
  "maxValue": 30,
  "minValue": 12,
  "stepValue": 1
}
```

For Air-to-Air heat pumps, typically the `operationMode`, `roomTemperature`, `fanSpeed` and `econoMode` can be scheduled. Please note that `onOffMode` cannot be scheduled. This is included in the `operationMode` characteristic.

```json
"actionTypes": {
    "operationMode": {
      "settable": false,
      "values": [
        "fanOnly",
        "heating",
        "cooling",
        "auto",
        "dry",
        "off"
      ]
    },
    "roomTemperature": {
      "heating": {
        "settable": false,
        "stepValue": 0.5,
        "minValue": 10,
        "maxValue": 30
      },
      "cooling": {...},
      "auto": {....}
    },
    "fanSpeed": {
      "heating": {
        "currentMode": {
          "settable": false,
          "values": [
            "auto",
            "quiet",
            "fixed"
          ]
        },
        "modes": {
          "fixed": {
            "stepValue": 1,
            "minValue": 1,
            "maxValue": 5,
            "settable": false
          }
        }
      },
      "cooling": {....},
      "auto": {....},
      "dry": {...},
      "fanOnly": {....},
    "econoMode": {
      "settable": false,
      "values": [
        "on",
        "off"
      ]
    }
  }
}
```

##### 3.4 schedule.modes.{mode}.schedules

Object that contains the configuration of each schedule , see also `schedule.modes.*.currentSchedule`

```json
"schedules": {
  "0": {...},
  "1": {...},
  "2": {...}
}
```

##### 3.4.1 schedule.modes.{mode}.schedules.{scheduleId}.name

Each schedules can contain a customer set name.

```json
"schedules": {
"0": {
  "name": {
    "maxLength": 32,
    "settable": false,
    "value": ""
  },
```

##### 3.4.2 schedule.modes.{mode}.schedules.{scheduleId}.meta

This object contains metaData of the individual schedule configuration.

##### 3.4.2.1 schedule.modes.{mode}.schedules.{scheduleId}.meta.actionPeriods

The list of allowed periods inside the actions. The keys represent a certain period for which the actions are scheduled. Possible values are `monday` until `sunday` or `weekdays` and `weekend`.

```json
"schedules": {
  "0": {
    "name": {...},
    "meta": {
      "actionPeriods": [
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday"
      ],
      "isReadOnly": false
    }
    ...
  },
  "1":{
    "name": {...},
    "meta": {
      "actionPeriods": [
          "weekdays",
          "weekend"
      ],
      "isReadOnly": false
    }
    ...
  }
}
```

##### 3.4.2.2 schedule.modes.{mode}.schedules.{scheduleId}.meta.isReadOnly

Some devices might expose readOnly schedules.

```json
"schedules": {
"0": {
  "name": {...},
  "meta": {
    "actionPeriods": [....],
    "isReadOnly": true
  }
  ...
},
```

#### Action-based schedule configuration

**Characteristic name:** `schedule`

**Description:** You can update the schedule configuration to change the actions. The actions object specifies per day at which moment in time which state of the device will get updated.

You can change the schedule configuration by executing the following API call:

```plain
PUT /gateway-devices/{gatewayDeviceId}/management-points/{embeddedId}/schedule/{mode}/schedules
```

```json
{
  "0": {
    "actions": {
      "monday": {
        "10:00:00": {
          "operationMode": "off"
        },
        "11:00:00": {
          "operationMode": "heating",
          "roomTemperature": 21,
          "fanSpeed": {
            "currentMode": "auto"
          }
        },
        "12:00:00": {
          "operationMode": "cooling",
          "fanSpeed": {
            "currentMode": "fixed",
            "modes": {
              "fixed": 3
            }
          },
          "roomTemperature": 23,
          "econoMode": "on"
        }
      }
    }
  },
  "1": {
    "actions": {}
  },
  "2": {
    "actions": {}
  }
}
```

Please note: When updating the content of a schedule, the full schedule object of the mode must be included in the request body. This means that each `scheduleId` must be present.

#### Current block-based schedule

**Characteristic name:** `blockScheduleV2`

**Description:** You can change the current block schedule of your Daikin device by executing the following API call:

```plain
PUT /gateway-devices/{gatewayDeviceId}/management-points/{embeddedId}/block-schedule/{mode}/current
```

The `mode` value can be found in the `blockScheduleV2` object by requesting the state of your device. Possible values are `heating`, `cooling` and `any`. Changing the current schedule is done by providing the `scheduleId` in the request body together with `"enabled":true` or `"enabled":false`.

```json
"blockScheduleV2": {
  "settable": true,
  "value": {
    "currentMode": {...},
    "modes": {
      "heating": {
        "currentSchedule": {...},
        "enabled": {...},
        "meta": {
          "minBlockSize": 10,
          "timeStepMinutes": 10,
          "maxBlocksPerDay": 6,
          "blockTypes": {
            "roomTemperature": {
              "name": "roomTemperature",
              "minValue": 10,
              "maxValue": 30,
              "stepValue": 1,
              "unit": "C"
            }
          }
        },
        "schedules": {
          "blockScheduleHeatingRT1": {
            "name": {...},
            "defaultBlockValues": {
              "roomTemperature": {
                "name": "roomTemperature",
                "value": 40,
                "settable": true
              }
            },
            "meta": {
              "isReadOnly": true,
              "blockPeriods": [
                "monday",
                "tuesday",
                "wednesday",
                "thursday",
                "friday",
                "saturday",
                "sunday"
              ]
            },
            "blocks": {
              "monday": {
                "periods": [
                  {
                    "startTime": "08:00:00",
                    "endTime": "12:00:00",
                    "roomTemperature": 22
                  },
                  {
                    "startTime": "13:00:00",
                    "endTime": "17:00:00",
                    "roomTemperature": 22
                  }
                ]
              }
            }
          },
          "blockScheduleHeatingRT2":{...},
          "blockScheduleHeatingRT3":{...}
        }
      },
      "cooling": {....}
    }
  }
}
```

The `blockScheduleV2` object is very similar to the `schedule` object. The key differences are the meta data of each mode and the content of each schedule.

##### 1 blockScheduleV2.modes.{mode}.meta

All the meta data of the schedule functionality for each mode.

```json
"meta": {
  "minBlockSize": 10,
  "timeStepMinutes": 10,
  "maxBlocksPerDay": 6,
  "blockTypes": {
    "roomTemperature": {
      "name": "roomTemperature",
      "minValue": 10,
      "maxValue": 30,
      "stepValue": 1,
      "unit": "C"
    }
  }
}
```

- `minBlockSize`: The allowed minimum block size in minutes. This is the minimum time between the `startTime` and `endTime` in a block period.
  - e.g. "minBlockSize": 10, - Allowed: "startTime": "08:00:00", "endTime": "08:10:00" - Not allowed: "startTime": "08:00:00", "endTime": "08:05:00"
- `timeStepMinutes`: Indicates the granularity of time in which you can define blocks.
  - e.g. "timeStepMinutes": 10, - Allowed: - "startTime": "08:00:00", "endTime": "08:10:00" - "startTime": "08:10:00", "endTime": "08:20:00" - Not allowed: - "startTime": "08:05:00", "endTime": "08:15:00" - "startTime": "08:25:00", "endTime": "08:35:00"
- `maxBlocksPerDay`: The maximum number of blocks that can be defined per blockPeriod.
- `blockTypes`: The different settings that can be scheduled.

##### 2 blockScheduleV2.modes.{mode}.schedules.{scheduleId}.meta.blockPeriods

The list of allowed periods inside the blocks. The keys represent a certain period for which the actions are scheduled. For example: monday, tuesday, wednesday, ... Or weekdays vs weekend.

#### Block-based schedule configuration

**Characteristic name:** `blockScheduleV2`

**Description:** You can update the block schedule configuration to change the default block temperature and the blocks. The blocks object specifies per day during which periods a different temperature should be applied.

You can change the schedule configuration by executing the following API call:

```plain
PUT /gateway-devices/{gatewayDeviceId}/management-points/{embeddedId}/block-schedule/{mode}/schedules
```

```json
{
  "blockScheduleHeatingRT1": {
    "defaultBlockValues": {
      "roomTemperature": {
        "value": 20
      }
    },
    "blocks": {
      "monday": {
        "periods": [
          {
            "startTime": "08:00:00",
            "endTime": "12:00:00",
            "roomTemperature": 22
          },
          {
            "startTime": "13:00:00",
            "endTime": "17:00:00",
            "roomTemperature": 22
          }
        ]
      }
    }
  },
  "blockScheduleHeatingRT2": {
    "defaultBlockValues": {
      "roomTemperature": {
        "value": 20
      }
    },
    "blocks": {}
  },
  "blockScheduleHeatingRT3": {
    "defaultBlockValues": {
      "roomTemperature": {
        "value": 20
      }
    },
    "blocks": {}
  }
}
```

Please note:

- When updating the content of a schedule, the full schedule object of the mode must be included in the request body. This means that each `scheduleId` must be present.
- The `defaultBlockValues` object must always be included when updating the schedule content.

## 2. Sensor Info

### Sensory data

**Characteristic name:** `sensoryData`

**Description:** The values of this characteristic depend highly on the model of your device and contain measurements from the sensors. Each measurement consists of the current value and its unit. It can also contain metadata specifying the minimum, maximum and step value.

Possible values for this characteristic are:

- **roomTemperature:** The temperature of the room as measured by the Daikin device.
- **outdoorTemperature:** The temperature outside as measured by an outdoor unit.
- **leavingWaterTemperature:** The temperature of the water leaving from your Daikin Altherma heat pump to heat emitters such as radiators or underfloor heating.
- **roomHumidity:** The humidity in the room as measured by the Daikin device.
- **pm1Concentration:** The concentration of particles (also known as particulate matter or PM) in the air with a diameter less than 1 micrometers.
- **pm25Concentration:** The concentration of particles in the air with a diameter less than 2.5 micrometers.
- **pm10Concentration:** The concentration of particles in the air with a diameter less than 10 micrometers.

```json
"sensoryData": {
  "settable": false,
  "value": {
    "roomTemperature": {
      "settable": false,
      "unit": "°C",
      "value": 24,
      "stepValue": 1,
      "minValue": -25,
      "maxValue": 50
    },
    "outdoorTemperature": {
      "settable": false,
      "unit": "°C",
      "value": 24,
      "stepValue": 0.5,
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
      },
      "cooling": {
        "d": [ 0, 0, 0, 1, 2, 0, 2, 3, 0, 1, 1, 1, 1, 2, 1, 1, 2, 3, 1, 5, 7, null, null, null ],
        "w": [ 0, 0, 0, 0, 100, 30, 130, 0, 0, 0, 0, 100, null, null],
        "m": [ 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 264 ]
      }
    }
  }
}
```

There can be `electrical` and `gas` data. The data is split up between heating and cooling (if available). There are three arrays of data available. `"d"` contains 24 fields spread over the current day and the day before.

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

### Installer State

**Characteristic name:** `isInInstallerState`

**Description:** Set to `true` if your Daikin device has been set to installer mode via the user interface of the unit. If the device is in installer mode, it cannot be controlled.

### Emergency State

**Characteristic name:** `isInEmergencyState`

**Description:** Set to `true` if your Daikin device is in emergency operation. When the remote controller does not work due to battery failure or the absence thereof, use the switch on the unit to turn on emergency operation.

### errorCode

**Characteristic name:** `errorCode`

**Description:**If the device did not have an error, this value is empty. Otherwise, it contains the code of the error that occurred. An overview of error codes with their descriptions can be found [here](https://my.daikin.eu/content/dam/DASW/supportavdelningen/Felkoder_SM-TS3errorcode_chart.pdf).

### Error State

**Characteristic name:** `isInErrorState`

**Description:** Set to `true` if an error of high severity occurred on the device.

### Warning State

**Characteristic name:** `isInWarningState`

**Description:** Set to `true` if an error of low severity occurred on the device.

### Caution State

**Characteristic name:** `isInCautionState`

**Description:** Set to `true` if an error of medium severity occurred on the device.

### PowerfulMode Active

**Characteristic name:** `isPowerfulModeActive:`

**Description:**Set to `true` if powerful mode is active on the device.

### Mode Conflict

**Characteristic name:** `isInModeConflict`

**Description:** Set to `true` if the indoor unit is in a conflicting operation mode.

In case of multi-indoor systems, the indoor units cannot operate in incompatible operation modes (e.g. cooling and heating). When changing operation modes, priority will be given to the priority unit (see the manual of your indoor unit for more information). The non-priority units will be set to the standby mode in case the operation mode is not compatible with the selected operation mode on the priority indoor unit.

### HolidayMode Active

**Characteristic name:** `isHolidayModeActive`

**Description:**

The boolean characteristic isHolidayModeActive uses the device information to determine if the unit is in holiday mode. isHolidayModeActive will be `true` if holidayMode is enabled and the dates match.

## 4. Device configuration

### Custom name

**Characteristic name:** `name`

**Description:** The name a customer can set to identify his Daikin unit in the Onecta application:

### Control mode

**Characteristic name:** `controlMode`

**Description:** The control mode of a Daikin Altherma can be set to:

- roomTemperature
- leavingWaterTemperature
- externalRoomTemperature

The selected control mode (set by the installer) determines the temperature setpoint control.

#### roomTemperature

The installation uses a Daikin thermostat (e.g. https://www.daikin.eu/en_us/product-group/control-systems/brc1h.html ) to control the room temperature.

In the temperatureControl object you'll be able to control the room setpoint (roomTemperature). Besides the room setpoint, often another additional parameter will be available that allows control over the water temperature sent to the heat emitters.

#### leavingWaterTemperature

Room setpoint control is not possible. There is only control over the water temperature sent to the heat emitters.

#### externalRoomTemperature

An external thermostat is connected to the system. As such, room temperature control is not possible (controlled via the external thermostat). It is still possible to control the water temperature sent to the heat emitters.

### Setpoint mode

**Characteristic name:** `setpointMode`

**Description:** This functionality is for Altherma units only. The setpoint mode determines the desired leaving water or tank temperature. The setpoint mode value can only be set by an installer.

This characteristic can have one of the following values:

- **weatherDependent:** The desired leaving water or tank temperature (also referred to as "setpoint") is determined automatically by the weather-dependent curve configured by the installer. This curve defines how much the temperature must be at different outdoor temperatures. Depending on the configuration set by the installer, the offset of the weather-dependent curve can be adjusted via the `temperatureControl` characteristic with path `operationModes/{operationMode}/setpoints/leavingWaterOffset`.
- **fixed:** The desired leaving water or tank temperature is determined by a fixed value. Depending on the configuration set by the installer, the fixed leaving water setpoint can be adjusted via the `temperatureControl` characteristic with path `operationModes/{operationMode}/setpoints/leavingWaterTemperature`.
- **weatherDependentHeatingFixedCooling:** The setpoint of the leaving water temperature is determined by the weather-dependent curve when the unit is heating. The setpoint of the leaving water temperature is determined by a fixed value when the unit is cooling.
