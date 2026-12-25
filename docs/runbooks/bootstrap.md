# Bootstrap New Host

This page sets up a new Pi or rebuilds it.

**[Set up](#set-up)** · **[Rebuild](#rebuild-an-existing-host)** · **[Check](#check)** · **[Repair](#repair)** · **[Undo](#undo)**

## Before you start

- [ ] You have Raspberry Pi Imager and 1Password.
- [ ] The [Ansible setup](ansible-playbooks.md#set-up) is complete.
- [ ] You know the SSH user of the Pi. The commands call it `<SSH user>`.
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

1. Find the Pi's direct LAN address. The commands call it `<LAN address>`.
2. At the Pi's console, read the system SSH fingerprint.

   ```bash
   ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
   ```

3. Connect to that exact address. Before you accept, compare the known-hosts entry or the enrollment prompt with the fingerprint. Stop on an unexpected key.

   **Not run**

   ```bash
   ssh -S none -o StrictHostKeyChecking=ask "<SSH user>@<LAN address>" hostname
   ```

4. The `ansible_host` of `home` is `192.168.1.200`, and later plays connect to it. If `<LAN address>` is different, enroll `192.168.1.200` too, with the same fingerprint check.

   **Not run**

   ```bash
   ssh -S none -o StrictHostKeyChecking=ask "<SSH user>@192.168.1.200" hostname
   ```

5. Turn Tailscale off on the Mac, so that the name gives the LAN address. The `ssh` commands of other runbooks use the name, so enroll it too, with the same fingerprint check.

   **Not run**

   ```bash
   ssh -S none -o StrictHostKeyChecking=ask "<SSH user>@home.mrugesh.net" hostname
   ```

6. Turn Tailscale on again.

### 3. Run the plays

> [!CAUTION]
> For a rebuild, do not run `site.yml` or `apps.yml` before you restore the data. Either can start Home Assistant and Homebridge.

These plays have no dry run: a new host has no Docker or Tailscale yet. The [rehearsal](#rehearse-before-erasing) is their test.

1. Check the `home` entry in the site inventory.
2. Review its host variables and app groups.
3. From `ansible/`, run the bootstrap play. It fixes locale warnings and configures passwordless sudo.

   **Not run**

   ```bash
   ansible-playbook playbooks/bootstrap.yml -l home -e "ansible_host=<LAN address>" --ask-become-pass
   ```

   **You see:** `unreachable=0` and `failed=0` in the play recap.

4. Run the services play. It joins the tailnet, installs dnsmasq for [away access](away-access.md) and deploys the [HTTPS names](https-names.md). Approve the 1Password read of the [one-time auth key](../reference/secrets.md#make-a-new-key) and of the [proxy DNS token](../reference/secrets.md#proxy-dns-token).

   **Not run**

   ```bash
   ansible-playbook playbooks/services.yml -l home -e "ansible_host=<LAN address>"
   ```

   **You see:** `unreachable=0` and `failed=0`.\
   **If not:** go to [Repair](#repair).

5. Check for a pending exit-node approval, if one is required.
6. After a rebuild, the Pi has a new Tailscale address. [Change the 1Password field and apply](away-access.md#new-address).
7. For a new host, [deploy the apps](#deploy-the-apps).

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
6. Make a fresh private directory (`0700`) on encrypted storage outside Git. The commands call it `<backup folder>`.
7. Copy the full mounts, including dotfiles, and preserve numeric owners and permissions. Include HA `.storage`, custom integrations and recorder data, and Homebridge `persist/`, `accessories/`, `node_modules/` and UI backups. Back up required external stores and extra mounts too. For each mount, replace `<source mount>` and give a distinct `<app>` name for the archive:

   **Not run**

   ```bash
   umask 077
   ssh -S none -T -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
     'sudo -n tar --numeric-owner -czf - -C <source mount> .' \
     > "<backup folder>/<app>.tgz"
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

This rehearsal verifies provisioning, not real app recovery. It uses an OrbStack guest, with no live data, HomeKit identity or tailnet join. Run each command from `ansible/`, in one checkout. Git ignores the folder `.scratchpad/rehearsal/`.

> [!WARNING]
> These plays can replace Homebridge if they reach the Pi. Each play must have `-i ../.scratchpad/rehearsal/hosts.yml` and `-l rehearsal`, and the inventory must name only the guest.

#### Prepare the guest

1. Make the folder of the rehearsal.

   **Not run**

   ```bash
   mkdir -p -m 700 ../.scratchpad/rehearsal
   ```

2. Make a throwaway key.

   **Not run**

   ```bash
   ssh-keygen -t ed25519 -N '' -C rehearsal -f ../.scratchpad/rehearsal/id_ed25519
   ```

3. Make the guest. Do not add `--isolate-network`, because the Mac cannot then reach the guest by SSH.

   **Not run**

   ```bash
   orb create --isolated -a arm64 debian:trixie rehearsal
   ```

4. Read the package lists in the guest.

   **Not run**

   ```bash
   orb -m rehearsal -u root apt-get update
   ```

5. Install SSH and Python.

   **Not run**

   ```bash
   orb -m rehearsal -u root apt-get install -y openssh-server python3 python3-apt ca-certificates curl gnupg
   ```

6. Make the SSH folder of `root`.

   **Not run**

   ```bash
   orb -m rehearsal -u root install -d -m 700 /root/.ssh
   ```

7. Give `root` the throwaway key.

   **Not run**

   ```bash
   orb -m rehearsal -u root tee /root/.ssh/authorized_keys < ../.scratchpad/rehearsal/id_ed25519.pub
   ```

8. Make the Docker folder.

   **Not run**

   ```bash
   orb -m rehearsal -u root mkdir -p /etc/docker
   ```

9. Set the Docker storage driver to `vfs`. The default `overlay2` did not unpack the Homebridge image in this guest.

   **Not run**

   ```bash
   echo '{"storage-driver": "vfs"}' | orb -m rehearsal -u root tee /etc/docker/daemon.json
   ```

10. Read the SSH fingerprint in the guest.

    **Not run**

    ```bash
    orb -m rehearsal -u root ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
    ```

11. Find the address of the guest. The commands call it `<guest address>`.

    **Not run**

    ```bash
    orb info rehearsal
    ```

12. Enroll the guest key. Compare the fingerprint before you accept.

    **Not run**

    ```bash
    ssh -S none -o StrictHostKeyChecking=ask -i ../.scratchpad/rehearsal/id_ed25519 "root@<guest address>" hostname
    ```

13. Save this inventory as `../.scratchpad/rehearsal/hosts.yml`. Replace each value in `< >` with a made-up one, except `<guest address>`, which is the address from step 11. A PIN has three, two and three digits, with hyphens. A bridge ID has the form of a MAC address. Give each bridge a different ID.

    ```yaml
    all:
      children:
        homebridge_stack:
          hosts:
            rehearsal:
        homeassistant_stack:
          hosts:
            rehearsal:
      vars:
        ansible_host: <guest address>
        ansible_user: root
        ansible_ssh_private_key_file: "{{ inventory_dir }}/id_ed25519"
        ansible_ssh_args: "-o StrictHostKeyChecking=yes -o ControlMaster=auto -o ControlPersist=10m"
        ssh_permit_root_login: prohibit-password
        ssh_allow_users: root
        homeassistant_config_dir: /root/homeassistant
        homebridge_deploy_dir: /root/homebridge
        homebridge_pin: <made-up PIN>
        homebridge_bridge:
          name: Rehearsal
          username: "<bridge ID 1>"
          port: 51900
        homebridge_wiz_bridge:
          name: Rehearsal WiZ
          username: "<bridge ID 2>"
          port: 51901
        homebridge_elgato_bridge:
          name: Rehearsal Elgato
          username: "<bridge ID 3>"
          port: 51902
        homebridge_xiaomi_bridge:
          name: Rehearsal Xiaomi
          username: "<bridge ID 4>"
          port: 51903
    ```

The `-i` replaces the site inventory, so the plays read no secret of the site. The two `ssh_` settings keep the `root` login open after the bootstrap play. The role builds paths from `ansible_user`, so set the two folders.

#### Run the plays

1. Check the target. Stop if the list shows a host other than `rehearsal`.

   **Not run**

   ```bash
   ansible-playbook -i ../.scratchpad/rehearsal/hosts.yml playbooks/apps.yml -l rehearsal --list-hosts
   ```

   **You see:** `hosts (1):`, then `rehearsal`.

2. Run bootstrap.

   **Not run**

   ```bash
   ansible-playbook -i ../.scratchpad/rehearsal/hosts.yml playbooks/bootstrap.yml -l rehearsal --skip-tags hostname
   ```

3. Run services.

   **Not run**

   ```bash
   ansible-playbook -i ../.scratchpad/rehearsal/hosts.yml playbooks/services.yml -l rehearsal --skip-tags tailscale-configure,dnsmasq,traefik
   ```

4. Run apps.

   **Not run**

   ```bash
   ansible-playbook -i ../.scratchpad/rehearsal/hosts.yml playbooks/apps.yml -l rehearsal
   ```

   **You see:** `unreachable=0` and `failed=0` in the play recap, after each of steps 2 to 4.

5. Check that each app runs.

   **Not run**

   ```bash
   orb -m rehearsal -u root docker ps
   ```

6. Delete the guest.

   **Not run**

   ```bash
   orb delete -f rehearsal
   ```

7. Remove its host key.

   **Not run**

   ```bash
   ssh-keygen -R "<guest address>"
   ```

8. Delete the folder of the rehearsal.

   **Not run**

   ```bash
   rm -r ../.scratchpad/rehearsal
   ```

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

   **Not run**

   ```bash
   ssh-keygen -R "<LAN address>"
   ```

   If `<LAN address>` is not `192.168.1.200`, run the command again with `192.168.1.200`.

6. Remove the stale entry of the name.

   **Not run**

   ```bash
   ssh-keygen -R "home.mrugesh.net"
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

   **Not run**

   ```bash
   ssh -S none -T -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
     'sudo -n tar --numeric-owner -xzpf - -C <destination mount>' \
     < "<backup folder>/<app>.tgz"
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

4. From `ansible/`, deploy the apps. A new or rebuilt host gets no dry run; the [rehearsal](#rehearse-before-erasing) tests this play.

   **Not run**

   ```bash
   ansible-playbook playbooks/apps.yml -l home -e "ansible_host=<LAN address>"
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
