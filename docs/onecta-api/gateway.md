<!-- Copied from the Daikin ONECTA Cloud API developer portal, https://developer.cloud.daikineurope.com/docs/84e709f1-9d33-47e1-a93c-7f5cb8b8f12b/supported_features,
     saved on 2026-10-01 and converted to Markdown. Content © Daikin Europe N.V. -->

# Gateway features

The `gateway` management point contains the following characteristics:

## 1. Notifications

### Error code

**Characteristic name:** `errorCode`

**Description:** If the device did not have an error, this value is empty. Otherwise, it contains the code of the error that occurred. An overview of error codes with their descriptions can be found [here](https://my.daikin.eu/content/dam/DASW/supportavdelningen/Felkoder_SM-TS3errorcode_chart.pdf).

### Error state

**Characteristic name:** `isInErrorState`

**Description:** Set to `true` if an error occurred on the device

### Remote Firmware Update status

**Characteristic name:** `firmwareUpdateStatus`

**Description:** The status of an ongoing firmware update. Possible values are `in-progress` and `succeeded`.

### Remote Firmware Update supported

**Characteristic name:** `isFirmwareUpdateSupported`

**Description:** Indicates if the gateway supports remote firmware updates.

## 2. Device configuration

### IP address

**Characteristic name:** `ipAddress`

**Description:** The IP address of the network gateway

### MAC address

**Characteristic name:** `macAddress`

**Description:** The MAC address that identifies the gateway device

### Model info

**Characteristic name:** `modelInfo`

**Description:** The model number of the network gateway

### Firmware update

**Characteristic name:** `firmwareVersion`

**Description:** The current version of firmware that is installed on the network gateway

### Serial number

**Characteristic name:** `serialNumber`

**Description:** The serial number of the network gateway

### SSID

**Characteristic name:** `ssid`

**Description:** The default ssid name when the network gateway access point has been activated.

### Time zone

**Characteristic name:** `timeZone`

**Description:** The time zone set on the gateway, using the tz database format.

```json
"timeZone": {
    "settable": false,
    "value": "Europe/Brussels"
}
```

### Remote Firmware update

**Characteristic name:** `firmwareUpdate`

**Description:** The `firmwareUpdate` characteristic represents if a remote firmware update is available or not. The firmware update can also be started via the API but it should be implemented as such that user consent is required.

Please pay attention to the type of the firmware update. This can be one of:

- optional
- forced
- blocking

If the type is `optional` or `forced`, other API interaction will be possible. If the type is `blocking`, the API will only allow to start the remote firmware update, all other control via the API will be blocked.

```json
"firmwareUpdate": {
    "settable": true,
    "value": {
    "id": "706c4e5f-85b2-4fb9-9d50-30f49abf81f3",
    "description": "Firmware 1_0_0",
    "type": "optional",
    "version": "1_0_0"
    }
}
```

The Firmware update of the specified management point can be started with this API call:

```plain
PUT /gateway-devices/{gatewayDeviceId}/management-points/{embeddedId}/firmware/{firmwareId}
```

When the API call is used to trigger the firmware update process, The `firmwareUpdateStatus` object will be present in the devices state . The `firmwareUpdateStatus` value will indicate if the firmware update is still in progress or not. During the update, the system will automatically perform a reboot to complete the installation. During the reboot, the system will go temporary offline which might be noticeable when the value of `isCloudConnectionUp` turns to false.

```json
"firmwareUpdateStatus": {
    "settable": false,
    "value": "in-progress",
    "values": [
    "in-progress",
    "succeeded"
    ]
}
```

Once the update has been successfully completed, the `firmwareUpdateStatus` object will disappear again from the device state and the value of the `softwareVersion` characteristic will be updated.
