# Bootstrap New Host

This page sets up a new Pi or rebuilds it.

**[Set up](#set-up)** · **[Rebuild](#rebuild-an-existing-host)** · **[Check](#check)** · **[Repair](#repair)** · **[Undo](#undo)**

## Before you start

- [ ] You have Raspberry Pi Imager and 1Password.
- [ ] The [Ansible setup](ansible-playbooks.md#set-up) is complete.
- [ ] `INVENTORY` is the intended inventory path, `LAB_HOST` is its one target and `LAB_USER` is the SSH user.
- [ ] The Mac's public key belongs to an account listed in `default_github_users`.

### Strict Ansible SSH

`ansible/ansible.cfg` makes Ansible reject unknown or changed host keys. The plays share one SSH connection, which closes 10 minutes after its last use. Run the plays below from `ansible/`: Ansible reads that file from the current directory. A separate inventory needs the same `ansible_ssh_args` as `inventories/arpigesh/group_vars/all/main.yml`.

## Set up

### 1. Flash the card with Raspberry Pi Imager

1. Select the board and Raspberry Pi OS Lite (64-bit). For NVMe, use an NVMe-to-USB adapter or the Pi's Network Install (Ethernet, monitor and USB keyboard; hold Shift at power-on).
2. Review all saved Imager settings: hostname, time zone, Wi-Fi country and network, local user and password. There is no default `pi` login.
3. Enable public-key-only SSH with the Mac's public key.

### 2. First contact over the LAN

A router lease or DNS answer does not prove identity. For a new or rebuilt host, use the verified direct LAN SSH endpoint until the apps are deployed and checked, even after tailnet enrollment.

1. Set `LAN_ADDRESS` to the Pi's direct LAN address.
2. At the Pi's console, read the system SSH fingerprint.

   ```bash
   ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
   ```

3. Connect to that exact address. Before you accept, compare the known-hosts entry or the enrollment prompt with the fingerprint. Stop on an unexpected key.

   ```bash
   ssh -S none -o StrictHostKeyChecking=ask "${LAB_USER:?}@${LAN_ADDRESS:?}" hostname
   ```

4. Set `HOST_NAME` to the inventory's `ansible_host`, which is `home.<domain>` for `home`. Later plays connect to it.
5. Enroll that name too, with the same fingerprint check.

   ```bash
   ssh -S none -o StrictHostKeyChecking=ask "${LAB_USER:?}@${HOST_NAME:?}" hostname
   ```

### 3. Run the plays

> [!CAUTION]
> For a rebuild, do not run `site.yml` or `apps.yml` before you restore the data. Either can start Home Assistant and Homebridge.

1. Add the host to the private inventory.
2. Review its host variables and app groups.
3. From `ansible/`, run the bootstrap play. It fixes locale warnings and configures passwordless sudo.

   ```bash
   ansible-playbook playbooks/bootstrap.yml -i "${INVENTORY:?}" -l "${LAB_HOST:?}" -e "ansible_host=${LAN_ADDRESS:?}" --ask-become-pass
   ```

   **You see:** `unreachable=0` and `failed=0` in the play recap.

4. Run the services play. It joins the tailnet and deploys the [HTTPS names](https-names.md). Approve the 1Password read of the [one-time auth key](../reference/secrets.md#make-a-new-key) and of the [proxy DNS token](../reference/secrets.md#proxy-dns-token).

   ```bash
   ansible-playbook playbooks/services.yml -i "${INVENTORY:?}" -l "${LAB_HOST:?}" -e "ansible_host=${LAN_ADDRESS:?}"
   ```

   **You see:** `unreachable=0` and `failed=0`.\
   **If not:** go to [Repair](#repair).

5. Check for a pending exit-node approval, if one is required.
6. For a new host, [deploy the apps](#deploy-the-apps).

## Rebuild an existing host

> [!CAUTION]
> Do not erase the drive until every enabled app has a verified, recoverable backup and a known restore destination.

Use this order:

1. [Back up each enabled app](#back-up-each-enabled-app).
2. [Rehearse](#rehearse-before-erasing).
3. [Reimage](#reimage-and-enroll), and run the bootstrap and services plays.
4. [Restore the app data](#restore-app-data-before-first-start).
5. [Deploy the apps](#deploy-the-apps).

### Back up each enabled app

> [!WARNING]
> This backup stops Homebridge. Apple Home loses its accessories until Homebridge is up.

1. Reconcile the live apps with `<app>_stack` membership and `deploy_apps` in the exact target inventory.
2. Verify the source's [direct LAN SSH key](#2-first-contact-over-the-lan), active interface and address method, and any DHCP reservation. Do not assume Wi-Fi.
3. Record the live Compose settings, image versions and digests, and actual `docker inspect` mounts.
4. Resolve each replacement mount from its inventory and Compose:

   | App | Container mount | Replacement host path |
   |---|---|---|
   | Home Assistant | `/config` | `homeassistant_config_dir` |
   | Homebridge | `/homebridge` | `homebridge_deploy_dir/homebridge` |

5. Stop the apps.
6. Make a fresh private directory (`0700`) on encrypted storage outside Git. Set `BACKUP_DIR` to it.
7. Copy the full mounts, including dotfiles, and preserve numeric owners and permissions. Include HA `.storage`, custom integrations and recorder data, and Homebridge `persist/`, `accessories/`, `node_modules/` and UI backups. Back up required external stores and extra mounts too. For each mount, substitute the source path and a distinct archive name:

   ```bash
   umask 077
   ssh -S none -T -o StrictHostKeyChecking=yes "${LAB_USER:?}@${LAN_ADDRESS:?}" \
     'sudo -n tar --numeric-owner -czf - -C /path/to/source-mount .' \
     > "${BACKUP_DIR:?}/app.tgz"
   ```

8. Discard partial archives.
9. Extract each archive on private encrypted storage.
10. Compare file inventory, contents, owners and modes against the stopped source.
11. Check the required state. Matching Homebridge pairing counts alone is not enough.
12. Verify the archive checksums.
13. Keep a second encrypted copy.
14. If the apps restart before the wipe, take and verify a fresh stopped copy.

[Encrypted configuration snapshots](../reference/home-assistant.md#encrypted-snapshots) are optional and do not replace these backups.

### Rehearse before erasing

This rehearsal verifies provisioning, not real app recovery. Use no live data, HomeKit identities, tailnet join or production direnv settings.

> [!WARNING]
> These plays can replace Homebridge if they reach the Pi. Check that the inventory and host name only the guest.

1. Make an isolated Debian trixie ARM64 OrbStack guest. Use cloud-init to set the SSH user, public key and passwordless sudo.
2. Make a separate inventory with the same enabled apps and fictional settings. Set `REHEARSAL_INVENTORY` to its path and `GUEST` to the guest.
3. Enroll the guest key with its console fingerprint.
4. In a clean shell, put `ansible/.venv/bin` on `PATH`, and change to `ansible/`.
5. Set a made-up `HOMEBRIDGE_PIN` in the environment, for the apps play.
6. Run bootstrap.

   **Not run**

   ```bash
   ansible-playbook playbooks/bootstrap.yml -i "${REHEARSAL_INVENTORY:?}" -l "${GUEST:?}" --skip-tags hostname
   ```

7. Run services.

   **Not run**

   ```bash
   ansible-playbook playbooks/services.yml -i "${REHEARSAL_INVENTORY:?}" -l "${GUEST:?}" --skip-tags tailscale-configure,traefik
   ```

8. Run apps.

   **Not run**

   ```bash
   ansible-playbook playbooks/apps.yml -i "${REHEARSAL_INVENTORY:?}" -l "${GUEST:?}"
   ```

9. Require no failed or unreachable hosts, and check that each app starts.
10. Remove the disposable guest.

### Reimage and enroll

> [!CAUTION]
> The reimage erases the drive. Do not go on without the verified backups.

1. Power off over verified LAN SSH, and wait for the Pi to stop.
2. Remove the old machine from the Tailscale Admin Console to free its name.
3. [Reimage](#1-flash-the-card-with-raspberry-pi-imager) with the same site settings. If SSH was skipped, enable it from the Pi console.

   ```bash
   sudo systemctl enable --now ssh
   ```

4. Check the replacement address and fingerprint at the console.
5. Only for the confirmed replacement, remove the stale known-hosts entry of the address.

   ```bash
   ssh-keygen -R "${LAN_ADDRESS:?}"
   ```

6. Remove the stale entry of the name.

   ```bash
   ssh-keygen -R "${HOST_NAME:?}"
   ```

7. Repeat [first contact](#2-first-contact-over-the-lan).
8. Run only the [bootstrap and services plays](#3-run-the-plays).

On cloud-init hosts, use the hostname role, not a standalone `/etc/hosts` edit. The role also writes `99-fqdn.cfg` when the cloud-init config directory exists.

### Restore app data before first start

> [!CAUTION]
> Never run two copies with the same HomeKit identity. Do not overlay a configuration snapshot on a full restore.

1. Keep all app containers stopped.
2. Create the resolved destination mounts as empty directories.
3. Verify the LAN endpoint and each destination path.
4. Restore from the verified archives, without leaving a plaintext tarball on the host.

   ```bash
   ssh -S none -T -o StrictHostKeyChecking=yes "${LAB_USER:?}@${LAN_ADDRESS:?}" \
     'sudo -n tar --numeric-owner -xzpf - -C /path/to/destination-mount' \
     < "${BACKUP_DIR:?}/app.tgz"
   ```

5. Restore external state.
6. Check the extracted data, ownership and modes before you start anything.
7. Keep rollback copies.

For config-only recovery, [restore a verified snapshot](../reference/home-assistant.md#restore-a-snapshot), and recover omitted state before you start the apps.

### Deploy the apps

Homebridge keeps a restored `config.json` unless replacement is requested. Home Assistant writes the managed `configuration.yaml` and removes the legacy `http.yaml`.

1. Unlock 1Password.
2. In `ansible/`, allow direnv.
3. Reconcile the local Home Assistant settings that you need.

> [!WARNING]
> The next command can start, restart or replace Homebridge.

4. From `ansible/`, deploy the apps.

   ```bash
   ansible-playbook playbooks/apps.yml -i "${INVENTORY:?}" -l "${LAB_HOST:?}" -e "ansible_host=${LAN_ADDRESS:?}"
   ```

   **You see:** `unreachable=0` and `failed=0`.\
   **If not:** go to [Repair](#repair).

## Check

1. Check the Home Assistant integrations, automations and expected history.
2. Check the existing Homebridge Apple Home pairings.
3. Stop on missing state. Do not initialize or pair again around a bad restore.

For the names on the home network, use the [HTTPS names check](https-names.md#check).

## Repair

| You see | Do this |
| --- | --- |
| SSH refused | Check the address, and whether SSH is enabled at the console. Do not remove host keys to fix a refused connection. |
| Tailscale join failed | Unlock 1Password and [test the key without printing it](../reference/secrets.md#test-the-key-without-showing-it). Replace an expired or used key, and run only the services play again. |
| Home Assistant startup timeout | Check the container before you try again. The role waits 120 seconds for the port of Home Assistant, and the first start can take longer. |

## Undo

An erased drive cannot be undone. The backups are the way back: see [Restore app data](#restore-app-data-before-first-start).
