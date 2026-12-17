# Bootstrap New Host

Onboarding a new Raspberry Pi into the homelab.

## Prerequisites

- Raspberry Pi Imager on the Mac
- 1Password on the Mac, with the Tailscale auth key (see [Secrets Management](../reference/secrets.md))
- `make install` and `direnv allow` done in `ansible/`. direnv puts `ansible-playbook` on the `PATH` and sets the arpigesh inventory.
- The Mac's SSH key for `mrugesh` is a `raisedadead` GitHub key

## Quick Start

### 1. Flash the card with Raspberry Pi Imager

1. Device: the board's own entry, for example "Raspberry Pi 5".
2. OS: Raspberry Pi OS Lite (64-bit).
3. Storage: the boot drive. For an NVMe drive, put the drive in an NVMe-to-USB adapter on the Mac. If you have no adapter, use Network Install on the Pi: hold Shift at power-on. Network Install needs a display, a keyboard and an Ethernet cable.
4. Customisation (Imager fills in the last values; replace each one):
   - Hostname: `<hostname>`
   - Localisation: the capital city (this sets the time zone and the Wi-Fi country)
   - User: `mrugesh` and a password
   - Wi-Fi: the network name and password
   - Remote access: Enable SSH, public-key only, with the `raisedadead` key

There is no `pi` user and no default password.

### 2. First contact over the LAN

Remove old host keys, then connect:

```bash
ssh-keygen -R <hostname>.local
ssh mrugesh@<hostname>.local hostname
```

If `<hostname>.local` does not resolve, find the address in the router app.

Until the bootstrap play runs, `sudo` asks for the `mrugesh` password, and each login shows a locale warning. The bootstrap play sets passwordless `sudo` and makes the locales.

### 3. Add to Inventory

Edit `ansible/inventories/<site>/hosts.yml` and `host_vars/<hostname>.yml`. `ansible_user` comes from `group_vars/all/main.yml`. `ansible_host` is the Tailscale name; before the host joins the tailnet, give the LAN address with `-e ansible_host=<address>`.

### 4. Run the plays

```bash
cd ansible
ansible-playbook playbooks/bootstrap.yml -i inventories/<site>/hosts.yml -l <hostname> -e ansible_host=<address> --ask-become-pass
ansible-playbook playbooks/services.yml -i inventories/<site>/hosts.yml -l <hostname> -e ansible_host=<address>
ansible-playbook playbooks/apps.yml -i inventories/<site>/hosts.yml -l <hostname>
```

The services play joins the tailnet. 1Password asks you to approve the read of the Tailscale key.

## Rebuild an existing host

A rebuild erases the boot drive. Before you erase it, make a backup on the Mac. The backup is the only way back.

### Back up `home`

Put the backup in `~/Backups/homelab/<date>-pre-rebuild/` (mode 700). Make each file over `ssh home` while the host runs:

| File | Content | How |
| --- | --- | --- |
| `homebridge.tgz` | All of `/homebridge`, with `node_modules` and the Homebridge UI backups in `backups/instance-backups/` | `docker exec homebridge tar czf - -C / homebridge` (`persist/` is owned by root) |
| `scrypted-volume.tgz` | The Scrypted volume, copied cold | Stop `scrypted`, run `tar` in a container of the same image with `--network none` and the volume mounted read-only, then start `scrypted` |
| `compose/homebridge.yml`, `compose/scrypted.yml` | The live `docker-compose.yml` files | `cat` |
| `home-extras.tgz` | The Tailscale certificate pair in `/home/mrugesh` (kept, not restored) | `tar czf -` |
| `boot-config.txt` | `/boot/firmware/config.txt` | `cat` |
| `image.txt` | The Homebridge image, its version label and its digest | `docker inspect`, `docker image inspect` |
| `plugins.txt` | The Homebridge plugin versions | `npm ls --depth=0` in `/homebridge` |
| `lan.txt` | The Wi-Fi address and the address method | `ip -br addr show wlan0`, `ip link show wlan0`, `nmcli -g ipv4.method con show preconfigured` |
| `pairing-live.txt`, `pairing-baseline.txt` | The number of paired clients for each `AccessoryInfo.*.json`, on the host and in the extracted archive | A Python line that reads `pairedClients` |
| `SHA256SUMS` | A checksum for each file | Written last |

Keep `node_modules` in the archive. If it is missing, the Homebridge image installs the newest Homebridge and plugin versions at start.

Then make the checks:

1. Extract both archives into a temporary folder on the Mac, and delete the folder after.
2. Make sure that `pairing-live.txt` and `pairing-baseline.txt` are the same. This shows that the pairing files in the archive are complete.
3. Write the checksums:

   ```bash
   find . -type f ! -name 'SHA256SUMS*' -print0 | xargs -0 shasum -a 256 > SHA256SUMS.tmp && mv SHA256SUMS.tmp SHA256SUMS
   ```

4. Make sure that the checksums are correct:

   ```bash
   shasum -a 256 -s -c SHA256SUMS
   ```

Do not erase the boot drive until all the checks pass.

### Get the Tailscale key

Make a one-time, pre-approved auth key with tag `tag:services`, and save it in 1Password at `op://1P-CLI-AND-API/Tailscale-Homelab-Auth-Key/credential`. Then test it without showing it, in `ansible/`:

```bash
op read --account my.1password.com "op://1P-CLI-AND-API/Tailscale-Homelab-Auth-Key/credential" | grep -c '^tskey-auth-'
ansible localhost -m ansible.builtin.debug -a "msg={{ hostvars['home'].tailscale_auth_key is match('tskey-auth-') }}"
```

The first command prints `1`. The second prints `"msg": true`.

### Rehearse on a throwaway machine

Run the three plays on an isolated OrbStack Debian trixie machine before you erase the boot drive. The cloud-init file makes the user `mrugesh` with passwordless sudo and the `raisedadead` SSH key.

```bash
orb create --isolated -a arm64 -c <user-data.yml> debian:trixie home-rehearsal
ssh -o StrictHostKeyChecking=accept-new mrugesh@home-rehearsal.orb.local 'grep -q trixie /etc/os-release && sudo -n true && echo ready'
```

In `ansible/`, run each play with `-e ansible_host=home-rehearsal.orb.local`. Skip the hostname, the tailnet join and Homebridge. A rehearsal Homebridge would get the live PIN and tokens and use the same bridge IDs as `home`:

```bash
ansible-playbook playbooks/bootstrap.yml -l home -e ansible_host=home-rehearsal.orb.local --skip-tags hostname
ansible-playbook playbooks/services.yml -l home -e ansible_host=home-rehearsal.orb.local --skip-tags tailscale-configure
ansible-playbook playbooks/apps.yml -l home -e ansible_host=home-rehearsal.orb.local --skip-tags homebridge
```

Each recap must show `unreachable=0 failed=0`. Fix the cause of each failure in the roles, then run the play again. When all three pass, delete the machine:

```bash
orb delete -f home-rehearsal
ssh-keygen -R home-rehearsal.orb.local
```

### Flash and boot

1. `ssh home 'sudo poweroff'`. Wait for the activity light to stop, then remove the power.
2. In the Tailscale Admin Console, remove the old `home` machine. This frees the name `home`.
3. Write the boot drive with Raspberry Pi Imager, as in [Quick Start](#1-flash-the-card-with-raspberry-pi-imager), with hostname `home`, capital city New Delhi, the Wi-Fi network, and SSH with the `raisedadead` GitHub keys.
   - For the NVMe drive of the Raspberry Pi 5, use Network Install on the Pi itself: an Ethernet cable to the router, a display and a USB keyboard. Remove the power, hold Shift, and connect the power. The bootloader shows Network Install only when it detects the keyboard; if Shift does nothing, check that `lsusb` on the old OS lists the keyboard.
   - If you skip the Remote access screen, SSH stays off. Sign in at the console and run `sudo systemctl enable --now ssh`.
4. Put the drive back, if you removed it, and turn on the power.
5. Remove old host keys and connect over the LAN:

   ```bash
   ssh-keygen -R home.local
   ssh-keygen -R 192.168.1.200
   ssh-keygen -R home.<tailnet>.ts.net
   ssh -o StrictHostKeyChecking=accept-new mrugesh@home.local hostname
   ```

   If there is no answer after 5 minutes, find the address in the router app. If the host is not on the LAN, read the logs on the boot drive, or connect a cable for one boot.

### Run the plays on the fresh host

In `ansible/`, with `A=<the LAN address>`:

```bash
ansible-playbook playbooks/bootstrap.yml -l home -e ansible_host=$A --ask-become-pass
ssh -o BatchMode=yes mrugesh@$A 'sudo -n true && echo sudo-ok'
ansible-playbook playbooks/services.yml -l home -e ansible_host=$A
```

The services play joins the tailnet as `home`. 1Password can ask more than once to approve the read of the key. In the Tailscale Admin Console, approve `home` as an exit node if it shows "awaiting approval".

### Restore Homebridge

Restore the data before any Homebridge container starts, so that the Apple Home pairings stay:

```bash
scp ~/Backups/homelab/<date>-pre-rebuild/homebridge.tgz home:/tmp/
ssh home 'sudo mkdir -p /home/mrugesh/homebridge && sudo tar xzpf /tmp/homebridge.tgz -C /home/mrugesh/homebridge && rm /tmp/homebridge.tgz'
```

Compare the pairing counts on the host with `pairing-baseline.txt` before you continue.

### Deploy the apps

Unlock 1Password. In `ansible/`, direnv runs `ansible/.envrc`, which loads the Homebridge secrets from the Environment `homelab-homebridge`. If direnv shows an error, run `direnv allow` in `ansible/`, and check that the root `.envrc` sets `OP_ACCOUNT`. The Homebridge play keeps a restored `config.json`. It renders the template only if the file is missing or you explicitly request a replacement. For an encrypted configuration snapshot, [restore both services](home-display.md#restore-a-snapshot) before starting either container.

Run Homebridge first, then all apps:

```bash
ansible-playbook playbooks/apps.yml -l home --tags homebridge
ansible-playbook playbooks/apps.yml -l home
```

The Home Assistant role waits 120 s for port 8123. A first start can take longer. If the wait stops the play, run the same command again. The compose file has not changed, so the container is not made again.

## Troubleshooting

### SSH Connection Refused

```bash
# Check that the host is on the LAN
ping <hostname>.local
```

Make sure that Raspberry Pi Imager enabled SSH with the `raisedadead` public key. Remove old host keys with `ssh-keygen -R`.

### Locale Warnings

These are expected on fresh Raspberry Pi OS. The locale role fixes them.

### Tailscale Auth Failed

1. Generate a new one-time auth key at https://login.tailscale.com/admin/settings/keys.
2. Save it over the `credential` field of the 1Password item `Tailscale-Homelab-Auth-Key`.
3. Run the services play again.

If the play stops with `lookup_plugin.pipe(op read …) returned 1`, unlock 1Password, test the key (see [Get the Tailscale key](#get-the-tailscale-key)), and run the play again.
