<!-- Copied from the Daikin ONECTA Cloud API developer portal, https://developer.cloud.daikineurope.com/docs/84e709f1-9d33-47e1-a93c-7f5cb8b8f12b/supported_features,
     saved on 2026-10-01 and converted to Markdown. Content © Daikin Europe N.V. -->

# Outdoor Unit features

Features of Altherma or Air-to-air Heat Pumps are part of the `outdoorUnit` management point.

## 1. Notifications

### Error code

**Characteristic name:** `errorCode`

**Description:** If the device did not have an error, this value is empty. Otherwise, it contains the code of the error that occurred. An overview of error codes with their description can be found [here](https://my.daikin.eu/content/dam/DASW/supportavdelningen/Felkoder_SM-TS3errorcode_chart.pdf).

### Warning State

**Characteristic name:** `isInWarningState`

**Description:** Set to `true` if an error of low severity occurred on the device

### Caution state

**Characteristic name:** `isInCautionState`

**Description:** Set to `true` if an error of medium severity occurred on the device.

### Error State

**Characteristic name:** `isInErrorState`

**Description:** Set to `true` if an error of high severity occurred on the device

## 2. Device configuration

### Model info

**Characteristic name:** `modelInfo`

**Description:** The model number of the outdoor unit

### Software version

**Characteristic name:** `softwareVersion`

**Description:** The current version of software that is installed on the outdoor unit

### Serial number

**Characteristic name:** `serialNumber`

**Description:** The serial number of the outdoor unit.
