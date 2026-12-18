# Home Assistant

Use these naming rules when renaming devices with `hass-cli`. For deployment, see the [site guide](../sites/arpigesh.md#home-assistant).

## Naming rules

For accessories shared with Apple Home, use the same names in Home Assistant.

1. The device name is the accessory name in Apple Home, with the room: `<Room> Floor Lamp`.
2. The area is the Apple Home room: `<Room>`.
3. The entity ID is the domain and the device name in snake case: `light.<room>_floor_lamp`.
4. An entity for a feature adds the feature at the end: `sensor.<room>_wall_bulb_power`.
5. A device that is not in Apple Home keeps its integration name. Give it an area only.

Apple Home does not send a rename to Homebridge or to Home Assistant. If you rename an accessory in the Home app, rename the device in Home Assistant too.

Home Assistant does not apply rule 3 itself. When the device name has the room and the device has an area, it makes `light.<room>_<room>_floor_lamp`. Do not use **Recreate entity IDs**. Set each entity ID with `hass-cli entity rename`.

## Change a name with hass-cli

Set `HASS_URL` to the server URL and `HASS_TOKEN_REF` to the 1Password reference from your private operator configuration. `op run` supplies the resolved `HASS_TOKEN` to `hass-cli`.

```sh
HASS_TOKEN="${HASS_TOKEN_REF:?}" op run --account "${OP_ACCOUNT:?}" -- \
  uvx --from homeassistant-cli==1.0.1 hass-cli -s "${HASS_URL:?}" device list
```

Replace `device list` with one of these commands:

| Task | Command |
|------|---------|
| Rename a device | `device rename <device id> "<name>"` |
| Set the area of devices | `device assign <area id> <device id> ...` |
| Rename an entity ID | `-o json entity rename <old id> <new id>` |
| List areas | `area list` |

Do not trust the exit code. `hass-cli` exits 0 when Home Assistant refuses a change.

- `device rename` and `device assign` print `Successfully ...` for each device. Look for that line.
- `-o json entity rename` prints a list. Read `.[0].success`. It must be `true`.

Run one change, read its output, then run the next. Do not pipe a change into `grep` or `jq`, because a pipe hides the output that you must read.

Do not give `hass-cli` a device name for `device assign`. It matches the integration name, not the name you set. Use the device ID from `device list`.

## Do not commit

The repository is public. These Home Assistant and Homebridge values identify a device or the house. Keep them out of the repository:

- a MAC address, and a part of one. The default WiZ names end in the last 6 characters of the MAC: `WiZ RGBW Tunable <tail>`.
- a serial number, such as an Elgato serial
- a Yeelight device ID, which is the `unique_id` of its entity
- a HomeKit accessory ID, Homebridge bridge ID, pairing PIN or setup QR code
- an ADB serial number or the output of `adb devices`
- the list of rooms and the devices in each room, including screenshots and command output
- Home Assistant or Homebridge state, configuration, dashboard exports and backups, even encrypted ones

Use placeholders such as `light.<room>_floor_lamp` and `<host>` instead. Keep live values and exports outside the checkout. Do not paste them into agent chats or logs.

`.gitleaks.toml` catches common identifier and export formats, not every serial number, room name or device list. Review the diff by hand before committing. See [Public repository](secrets.md#public-repository).
