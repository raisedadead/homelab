# Updates

This page tells you what updates by itself, and how to bring the rest of the Pi up to date once a month.

**[What updates by itself](#what-updates-by-itself)** · **[Monthly round](#monthly-round)** · **[Check](#check)** · **[Repair](#repair)** · **[Undo](#undo)**

## What updates by itself

| Part | How it updates |
| --- | --- |
| Debian security fixes | The Pi installs them each day. It does not reboot by itself. |
| Other packages | In the [monthly round](#monthly-round) |
| Container images, Homebridge plugins and Ansible packages | Renovate opens pull requests, and merges some of them. A merge is not a deploy. |

The role `updates` sets the daily updates in [`bootstrap.yml`](../../ansible/playbooks/bootstrap.yml). A security fix for a library takes full effect after a reboot.

## Before you start

- [ ] The [Ansible setup](ansible-playbooks.md#set-up) is complete, with `direnv allow`, and 1Password is unlocked.
- [ ] Your checkout has no local changes.
- [ ] The time in `Asia/Kolkata` is not within 10 minutes of 00:13, 04:13, 08:13, 12:13, 16:13 or 20:13. Homebridge restarts itself at those times, so do no deploy then.

The round restarts Homebridge at least once, at the reboot. Apple Home cannot reach its accessories during a restart.

In the `ssh` commands, replace `<SSH user>` and `<LAN address>` with the SSH user and the [verified LAN address](bootstrap.md#2-first-contact-over-the-lan) of the Pi.

## Monthly round

### Merge the updates

1. Open the [Dependency Dashboard](https://github.com/raisedadead/homelab/issues/93).
2. Under **Pending Approval**, tick each major update that you want, and wait for its pull request.

   The first Homebridge or Home Assistant version of a new year is a major update. Renovate opens its pull request without a tick, and does not merge it.

3. In each pull request, read the release notes.
4. Merge each pull request that you want, one at a time. After each merge, wait until Renovate updates the next one and its checks pass.

### Get the code

1. From the repository root, go to `main`.

   ```bash
   git switch main
   ```

2. Get the merged changes.

   ```bash
   git pull
   ```

3. Do steps 2 to 4 of [Set up](ansible-playbooks.md#set-up) in `ansible/`.
4. From the repository root, take and verify an [encrypted snapshot](../reference/home-assistant.md#encrypted-snapshots).

### Upgrade the packages

> [!WARNING]
> The upgrade can restart Docker, and Homebridge with it. When a newer packaged kernel is out, the upgrade installs it over the kernel that runs now.

1. From `ansible/`, do the dry run in step 2 of [Usage](ansible-playbooks.md#usage), and read each change.
2. Do the update in step 3 of Usage.

### Reboot

Reboot in each round, also when the play says that no reboot is necessary.

> [!WARNING]
> The reboot restarts Homebridge.

1. From `ansible/`, do the dry run in step 4 of [Usage](ansible-playbooks.md#usage).
2. Do the reboot in step 5 of Usage.

### Deploy the services

1. From `ansible/`, do a dry run of the services, and read each change.

   ```bash
   ansible-playbook playbooks/services.yml -l home --check --diff
   ```

   **You see:** `failed=0`.

   The dry run can show `changed` for the Tailscale key, the landing page and Traefik when nothing is new.

> [!WARNING]
> If the next command restarts Docker, it restarts Homebridge.

2. Deploy the services.

   **Not run**

   ```bash
   ansible-playbook playbooks/services.yml -l home
   ```

   **You see:** `failed=0`.

### Deploy the apps

Read [Service changes](../sites/arpigesh.md#service-changes) first.

1. From `ansible/`, do a dry run of the apps, and read each change.

   ```bash
   ansible-playbook playbooks/apps.yml -l home --check --diff
   ```

   **You see:** `failed=0`.

> [!WARNING]
> The next command can restart or replace Homebridge.

2. Deploy the apps.

   **Not run**

   ```bash
   ansible-playbook playbooks/apps.yml -l home
   ```

   **You see:** `failed=0`.

## Check

1. Read the [system status](ansible-playbooks.md#check).
2. Do the [HTTPS names check](https-names.md#check).
3. Read the log of the daily updates.

   ```bash
   ssh -t -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
     'sudo tail -n 20 /var/log/unattended-upgrades/unattended-upgrades.log'
   ```

   **You see:** a newest line dated today or yesterday, and no line with `ERROR`.

4. In Apple Home, turn one light on and off.

## Repair

| You see | Do this |
| --- | --- |
| A play fails at `Allow Debian security updates only, with no automatic reboot` | Another file in `/etc/apt/apt.conf.d` on the Pi adds an origin or a reboot. Remove that setting. Then, from `ansible/`, run `ansible-playbook playbooks/bootstrap.yml -l home --tags updates --check --diff`, and run it again without `--check --diff`. |
| A package, Docker or an app does not work after the round | Go to [Undo](#undo). |

## Undo

> [!CAUTION]
> An encrypted snapshot does not hold the history of Home Assistant. An undo cannot bring it back from a snapshot.

Use the part that failed.

### A package

1. Find the old version in the apt history. Replace `<package>`.

   **Not run**

   ```bash
   ssh -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
     'grep <package> /var/log/apt/history.log'
   ```

2. Check that apt still offers that version. If it does not, stop here.

   **Not run**

   ```bash
   ssh -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
     'apt-cache madison <package>'
   ```

3. Install the old version. Replace `<old version>`.

   **Not run**

   ```bash
   ssh -t -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
     'sudo apt-get install <package>=<old version>'
   ```

4. Hold the package, so that no update installs the bad version again.

   **Not run**

   ```bash
   ssh -t -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
     'sudo apt-mark hold <package>'
   ```

5. When a fixed version is out, remove the hold.

   **Not run**

   ```bash
   ssh -t -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
     'sudo apt-mark unhold <package>'
   ```

### Docker

1. Do steps 1 and 2 of [A package](#a-package) for `docker-ce` and `docker-ce-cli`.

> [!WARNING]
> The next command restarts Docker, and Homebridge with it.

2. Install the old versions. Replace `<old version>`.

   **Not run**

   ```bash
   ssh -t -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
     'sudo apt-get install docker-ce=<old version> docker-ce-cli=<old version>'
   ```

3. Hold both packages.

   **Not run**

   ```bash
   ssh -t -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
     'sudo apt-mark hold docker-ce docker-ce-cli'
   ```

4. When a fixed version is out, remove the hold.

   **Not run**

   ```bash
   ssh -t -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
     'sudo apt-mark unhold docker-ce docker-ce-cli'
   ```

### Home Assistant

1. [Revert the change of its version on `main`](../reference/changes.md#undo).
2. Deploy it with the commands for [Home Assistant](../sites/arpigesh.md#home-assistant).
3. If its settings are damaged, [restore a snapshot](../reference/home-assistant.md#restore-a-snapshot). The snapshot does not hold the history.

### Homebridge

1. [Revert the change of its version on `main`](../reference/changes.md#undo).
2. Deploy it with the commands for [Homebridge](../sites/arpigesh.md#homebridge). An older image does not bring back an older Homebridge core.

### The daily updates

1. [Revert the role on `main`](../reference/changes.md#undo).
2. Remove the package.

   **Not run**

   ```bash
   ssh -t -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
     'sudo apt-get remove unattended-upgrades'
   ```
