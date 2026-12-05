<!-- Copied from the Daikin ONECTA Cloud API developer portal, https://developer.cloud.daikineurope.com/docs/84e709f1-9d33-47e1-a93c-7f5cb8b8f12b/supported_features,
     saved on 2026-10-01 and converted to Markdown. Content © Daikin Europe N.V. -->

# Device info

### Online status

All devices contain the `isCloudConnectionUp` attribute that informs you if the device is connected to the ONECTA Cloud or not.

### Unique device ID

All devices contain the `id` attribute to uniquely identify the system.

e.g.:

GET /gateway-devices/{id}

### Device type identifier

All devices contain the `deviceModel` attribute which identifies the type of device on a high level. The values can be :

- dx23
- dx4
- Altherma
- altherma4
- air-purifier
- home-control
- homehub
- NDJ

### Deprecated fields

Please do not use any of the following deprecated fields:

- `_id`
- `type`
- `timestamp`
- `embeddedId`
