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

## Native dashboard

Use the repository root on the LAN, with `uv`, `jq`, `age` and the 1Password CLI. Verify the script's configured LAN SSH target and host key. Set `OP_ACCOUNT` and `HA_TOKEN_REF` from private operator configuration. The token goes through `op run` to the Home Assistant WebSocket API over SSH.

Take a [verified snapshot](#encrypted-snapshots) before and after changes. To create the **Home** dashboard once, without changing the default **Overview**:

```sh
HASS_TOKEN="${HA_TOKEN_REF:?}" op run --account "${OP_ACCOUNT:?}" -- scripts/home-dashboard seed
```

Seeding again preserves the saved dashboard. Initially, light tiles toggle lights; speakers and weather are informational. Edit and save cards in HA; new devices do not automatically add cards. HA owns the saved layout. Ansible manages deployment and `configuration.yaml`, not UI edits. Do not edit `.storage` directly.

Use the same command with these arguments in place of `seed`:

| Arguments | Purpose |
|---|---|
| `preview` | Check whether seeding would create or keep the dashboard. |
| `status` | Show the revision and counts without private labels or IDs. |
| `show \| jq '[.views[].sections[].cards[].type]'` | Pipe private JSON to a trusted local filter; print only the needed result. |
| `diff <revision> --view now '.max_columns = 2'` | Preview a change on the named view. Review the fields and candidate revision. |
| `edit <revision> --view now '.max_columns = 2' --approve <candidate>` | Apply exactly the reviewed change after approval and a verified snapshot. |

Use one editor at a time. The CLI checks the revision before saving and reads back the result, but HA cannot atomically reject concurrent changes. If a seed stops after creating the sidebar entry, inspect it in HA before retrying. Never delete a populated dashboard to rerun the seed. Keep private values out of jq arguments and command output.

## Encrypted snapshots

From the Mac, check the script's configured 1Password account, source LAN SSH target and mount paths. Verify the system SSH host key for that exact address and require passwordless sudo. Run `scripts/home-snapshot init` only if no identity exists. It creates the age identity in 1Password; keep the original identity for recovery.

```sh
file=$(scripts/home-snapshot snapshot) && scripts/home-snapshot verify "$file"
```

SSH streams the config directly into age. Verification decrypts in memory and checks required state, including Homebridge pairing data. Keep verified ciphertext outside Git and retain access to the original vault item.

These on-demand copies contain credentials and are not an atomic backup of both apps. They exclude recorder history, logs, old backups and installed plugins; they do not cover Scrypted or Apple Home automations. For a rebuild, take [full stopped-app backups](../runbooks/bootstrap.md#back-up-each-enabled-app).

### Restore a snapshot

Verify the archive with `scripts/home-snapshot verify "${file:?}"`. Keep both services stopped and confirm their mount paths. Set `PI_HOST` to the SSH user and independently verified replacement LAN address, `OP_ACCOUNT` to the approved account and `AGE_KEY_REF` to the original identity's secret reference. Stream to a fresh staging directory on the replacement, not to either live mount:

```sh
set -o pipefail
op read --account "${OP_ACCOUNT:?}" "${AGE_KEY_REF:?}" |
  age -d -i - "${file:?}" |
  ssh -S none -T -o BatchMode=yes -o StrictHostKeyChecking=yes "${PI_HOST:?}" \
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
