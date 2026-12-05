<!-- Copied from the Daikin ONECTA Cloud API developer portal, https://developer.cloud.daikineurope.com/docs/84e709f1-9d33-47e1-a93c-7f5cb8b8f12b/general_concepts,
     saved on 2026-10-01 and converted to Markdown. Content © Daikin Europe N.V. -->

# General concepts

## Overview

The class diagram below gives a high-level overview of the main concepts used in the ONECTA Cloud.

Check the schemas in the API specifications to view their representation in the ONECTA data model.

### Site

Sites are the top-level object and represent a geographical location that a user generally would consider to be a single building, or part of a building, to manage. A user can have multiple sites linked to his account.

_Example:_ A residential home, an apartment, an office, or a shop.

### Gateway device

A gateway device represents the physical entity that connects Daikin units to the cloud.

_Example:_ The Wireless LAN adapter module

Data model extract:

```json
[
  {
    "_id": "5dcbd2d00dc178001b819ec1",
    "isCloudConnectionUp": {
      "settable": false,
      "name": "isCloudConnectionUp",
      "value": true
    },
    "embeddedId": "181200041",
    "deviceModel": "dx4",
    "type": "dx4",
    "managementPoints": [],
    "id": "5dce75434af052001bce288d",
    "timestamp": "2019-11-15T12:51:09.635Z"
  }
]
```

### Management point

A management point bundles a part of the functionality of a Daikin unit. For example, a Daikin unit can have both domestic hot water and climate control functionality. Network gateway functionality is also exposed as a management point.

_Examples:_ 1st floor climate control, domestic hot water tank, living room heat pump indoor unit.

In the ONECTA Cloud, a limited number of different management point types, based on the different high-level functionalities, are supported. An overview is given [here](https://developer.cloud.daikineurope.com/docs/84e709f1-9d33-47e1-a93c-7f5cb8b8f12b/general_concepts#doc-heading-management-point-overview).

Data model extract:

```json
{
  "embeddedId": "0",
  "managementPointType": "gateway",
  "managementPointCategory": "secondary",
  "name": {
    "name": "name",
    "settable": true,
    "maxLength": 64,
    "value": "Gateway"
  },
  "firmwareVersion": {
    "name": "firmwareVersion",
    "settable": false,
    "value": "438CC070000"
  },
  "modelInfo": {
    "name": "modelInfo",
    "settable": false,
    "value": "BRP069C4x"
  },
  "ipAddress": {
    "name": "ipAddress",
    "settable": false,
    "value": "10.0.1.27"
  },
  "macAddress": {
    "name": "macAddress",
    "settable": false,
    "value": "00:23:7e:f8:ae:49"
  },
  "errorCode": {
    "name": "errorCode",
    "settable": false,
    "value": ""
  },
  "isInErrorState": {
    "name": "isInErrorState",
    "settable": false,
    "value": false
  }
}
```

### Dynamic changes

The managementPoint objects change as the Daikin device changes. You should always be aware of possible changes.

_Examples:_

- The operation mode of a device is put to `standby`. The temperatureControl object, part of the climateControl management point, can indicate it is no longer settable.
- The unit is put in holiday mode, disabling all control until holiday mode is deactivated.

### Characteristic

Characteristics are the bottom-level containers for capturing functionality, such as turning a climate control management point ON or OFF; they can be either settable or read-only.

_Example:_ A climate control management point might have the following characteristics:

1. A characteristic to turn ON and OFF the heat pump indoor unit,
2. A characteristic to report the current room temperature,
3. A characteristic to set the desired room temperature.

Characteristics consists of a `value` attribute and a number of metadata attributes. The metadata attributes are relevant for presentation purposes and for managing the characteristic.

_Example:_ A desired room temperature control characteristic might have a setting range defined by a minimum and maximum value, and specify that the temperature value is given in degrees Celsius.

Characteristics also have a `settable` Boolean value. The value can change depending on the state of the unit. Settable only indicates if the `value` of a characteristic can be changed. There are simple characteristics and object characteristics. The Cloud API supports PATCH calls to update the value of characteristics.

#### Update simple characteristics

Characteristics that represent one value can be updated without the path value.

_Characteristic object example:_

```json
"name": {
  "value": "myManagementPoint",
  "settable": true,
  "maxLength": 64
}
```

The "name" characteristic can be found in each management point and could be changed as described below:

`PATCH /gateway-devices/{gatewayDeviceId}/management-points/{embeddedId}/characteristics/name`

_Body example:_

```json
{
  "value": 32
}
```

The `gatewayDeviceId` can be found with the `GET /gateway-devices` call. The `embeddedId` is the embedded ID of the management point.

#### Update object characteristics

Characteristics can combine simple characteristics to an object. You can patch individual values of these object characteristics by specifying the path of the value in the object.

_TemperatureControl object example:_

```json
"temperatureControl": {
  "ref": "#temperatureControl",
  "settable": true,
  "value": {
    "operationModes": {
      "heating": {
        "setpoints": {
          "roomTemperature": {
            "value": 25,
            "settable": true,
            "minValue": 20,
            "maxValue": 30
          },
          ...
        }
      }
    },
    ...
  }
}
```

The "temperatureControl" characteristic has an object as value. To update the roomTemperature setpoint you can patch as described below:

`PATCH /gateway-devices/{gatewayDeviceId}/management-points/{embeddedId}/characteristics/temperatureControl`

_Body example:_

```json
{
  "path": "/operationModes/heating/setpoints/roomTemperature",
  "value": 22
}
```

The `gatewayDeviceId` can be found with the `GET /gateway-devices` call. The `embeddedId` is the embedded ID of the management point.

## Management point overview

The object diagram below gives a more practical approach as to some management point types you can expect in an object diagram with corresponding data.

### Network gateway

The `gateway` management point type represents the physical entity that connects Daikin devices to the ONECTA Cloud.

### Climate control

The `climateControl` management point type is a virtual device that represents a thermostat-like device to monitor and control the temperature of a room. A Daikin device with climate control functionality can heat up or cool down a room or area.

_Example:_ The floor heating in the living room.

### Domestic hot water tank

The `domesticHotWaterFlowThrough` and `domesticHotWaterTank` management point types represent a Daikin unit's built-in functionality or device to produce domestic hot water. In case of `domesticHotWaterFlowThrough`, the complete domestic hot water (DHW) functionality is built into the indoor unit heat pump and produces hot water on demand, also known as instant DHW. In case of `domesticHotWaterTank`, the DHW functionality is provided by a tank.

_Example:_ Shower water

### Indoor unit hydro

The `indoorUnitHydro` management point type represents the indoor unit of an air-to-water heat pump indoor unit.

_Example:_ Daikin Altherma

### Outdoor unit

The `outdoorUnit` management point type represents the outdoor unit of a heat pump outdoor unit.

### User interface

The `userInterface` management point type represents the physical display that is either built into or connected to the system.
