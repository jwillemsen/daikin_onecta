<!-- Copied from the Daikin ONECTA Cloud API developer portal, https://developer.cloud.daikineurope.com/docs/84e709f1-9d33-47e1-a93c-7f5cb8b8f12b/supported_features,
     saved on 2026-10-01 and converted to Markdown. Content © Daikin Europe N.V. -->

# User Interface features

Features of the Altherma MMI are part of the `userInterface` management point.

## 1. Notifications

### Remote Firmware Upate status

**Characteristic name:** `firmwareUpdateStatus`

**Description:** The status of an ongoing firmware update. Possible values are `in-progress` and `succeeded`.

### Firmware update

**Characteristic name:** `firmwareUpdate`

**Description:** This specifies if a new firmware version is available. Three types are available:

- optional: the update can be skipped by the user
- forced: the update cannot be skipped by the user, but the API is still functional
- blocking: the API is blocked until the firmware is updated

## 2. Device configuration

### Model info

**Characteristic name:** `modelInfo`

**Description:** The model number of the user interface

### Software version

**Characteristic name:** `softwareVersion`

**Description:** The current version of software that is installed on the user interface

### SGTIN

**Characteristic name:** `sgtin`

**Description:** The Serialised Global Trade Item Number (SGTIN) of the user interface.

### Remote Firmware update

**Characteristic name:** `firmwareUpdate`

**Description:** The `firmwareUpdate` characteristic represents if a remote firmware update is available or not. The firmware update can also be started via the API but it should be implemented as such that user consent is required. More details about this can be found in the section about the gateway management point features.
