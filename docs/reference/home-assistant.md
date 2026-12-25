# Home Assistant

This page gives the role of Home Assistant, the naming rules, the data tools and the values to keep out of Git. For deployment, see the [site guide](../sites/arpigesh.md#home-assistant).

## What Home Assistant is for

Homebridge is the main way to add and control devices, and Apple Home holds the scenes and automations. Home Assistant is second. Use it for three things:

1. A dashboard with history.
2. Devices that Homebridge has no good way to add.
3. A second way to switch a light when Homebridge is down.

Do not make automations in Home Assistant. Do not add its HomeKit Bridge, because a light then appears twice in Apple Home.

For a new device, look for a maintained [Homebridge plugin](../runbooks/homebridge.md#add-a-plugin) first. Use Home Assistant only if there is none. The [site guide](../sites/arpigesh.md#main-app-for-each-device) gives the main app of each kind of device.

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

Set `OP_ACCOUNT` to the 1Password account, and `HASS_TOKEN_REF` to the 1Password reference from your private operator configuration. Replace `<server URL>` with the server URL. `op run` supplies the resolved `HASS_TOKEN` to `hass-cli`.

**Not run**

```sh
HASS_TOKEN="${HASS_TOKEN_REF:?}" op run --account "${OP_ACCOUNT:?}" -- \
  uvx --from homeassistant-cli==1.0.1 hass-cli -s "<server URL>" device list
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

## Encrypted snapshots

From the Mac, check the script's configured 1Password account, source LAN SSH target and mount paths. Verify the system SSH host key for that exact address and require passwordless sudo. Run `scripts/home-snapshot init` only if no identity exists. It creates the age identity in 1Password; keep the original identity for recovery.

```sh
file=$(scripts/home-snapshot snapshot) && scripts/home-snapshot verify "$file"
```

SSH streams the config directly into age. Verification decrypts in memory and checks required state, including Homebridge pairing data. Keep verified ciphertext outside Git and retain access to the original vault item.

These on-demand copies contain credentials and are not an atomic backup of both apps. They exclude recorder history, logs, old backups and installed plugins; they do not cover Apple Home automations. For a rebuild, take [full stopped-app backups](../runbooks/bootstrap.md#back-up-each-enabled-app).

### Restore a snapshot

> [!CAUTION]
> This restore replaces the data of both apps. Homebridge is stopped during the restore, and the apps deploy at the end can restart or replace it.

Verify the archive. Replace `<snapshot file>`.

**Not run**

```sh
scripts/home-snapshot verify "<snapshot file>"
```

Keep both services stopped and confirm their mount paths. Set `OP_ACCOUNT` to the approved account and `AGE_KEY_REF` to the original identity's secret reference. Replace `<SSH user>` and `<LAN address>` with the SSH user and the independently verified replacement LAN address. Stream to a fresh staging directory on the replacement, not to either live mount:

**Not run**

```sh
set -o pipefail
op read --account "${OP_ACCOUNT:?}" "${AGE_KEY_REF:?}" |
  age -d -i - "<snapshot file>" |
  ssh -S none -T -o BatchMode=yes -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
    'umask 077 && mkdir "$HOME/home-restore" && sudo -n tar -xzpf - --numeric-owner -C "$HOME/home-restore" 2>/dev/null'
```

If any stage fails, do not use the extracted data. Check the staged contents and permissions. Keep the old mounts for rollback and replace both with the corresponding staged directories, preserving ownership and modes. Recover omitted state, including Homebridge plugin dependencies from the saved manifest, before startup. Do not overlay these files on a full restore or run two copies with the same HomeKit identity. Follow [Deploy the apps](../runbooks/bootstrap.md#deploy-the-apps) without requesting Homebridge config replacement. Verify the dashboard, UI settings and existing pairings before retiring the old data.

## Do not commit

The repository is public. These Home Assistant and Homebridge values identify a device or the house. Keep them out of the repository:

- a MAC address, and a part of one. The default WiZ names end in the last 6 characters of the MAC: `WiZ RGBW Tunable <tail>`.
- a serial number, such as an Elgato serial
- a Yeelight device ID, which is the `unique_id` of its entity
- a HomeKit accessory ID, Homebridge bridge ID, pairing PIN or setup QR code
- the list of rooms and the devices in each room, including screenshots and command output
- Home Assistant or Homebridge state, configuration, dashboard exports and backups, even encrypted ones

Use placeholders such as `light.<room>_floor_lamp` and `<host>` instead. Keep live values and exports outside the checkout. Do not paste them into agent chats or logs.

`.gitleaks.toml` catches common identifier and export formats, not every serial number, room name or device list. Review the diff by hand before committing. See [Public repository](secrets.md#public-repository).
