# Homebridge

You get Homebridge on the Pi, with the plugin versions that Git lists.

**[Set up](#set-up)** · **[Add a device](#add-a-device)** · **[Add a plugin](#add-a-plugin)** · **[Update a plugin](#update-a-plugin)** · **[Check](#check)** · **[Repair](#repair)** · **[Undo](#undo)** · **[Restore](#restore)**

The image gives the Homebridge core version. `homebridge_plugins` in the [role defaults](../../ansible/roles/apps/homebridge/defaults/main.yml) gives each plugin version.

A deploy does these things:

- It stops before any change if a plugin is installed that `homebridge_plugins` does not list.
- It installs each plugin that is not at its version, then restarts Homebridge.
- It fails if the web page or a bridge port does not open.

The stop reads only `package.json`. It does not see a plugin that someone installed with `npm install --no-save`.

Apple Home cannot reach the accessories during a restart. In the rehearsal on a Mac, all ports were open after 4 seconds, and the health check passed after about 1 minute. The Pi can be slower.

## Before you start

- [ ] The [Ansible setup](ansible-playbooks.md#set-up) is complete, and 1Password is unlocked.
- [ ] You did the checks of [Service changes](../sites/arpigesh.md#service-changes).
- [ ] Your checkout is on `main` and is up to date.
- [ ] The time in `Asia/Kolkata` is not within 10 minutes of 00:13, 04:13, 08:13, 12:13, 16:13 or 20:13. Homebridge restarts itself at those times.

In the `ssh` commands, replace `<SSH user>` and `<LAN address>` with the SSH user and the verified address of the Pi.

## Set up

Use these steps for each deploy. For a new host, use [Bootstrap and rebuild](bootstrap.md): a dry run of a new host does not work.

1. From the repository root, take an [encrypted snapshot](../reference/home-assistant.md#encrypted-snapshots).

   **Not run**

   ```bash
   scripts/home-snapshot snapshot
   ```

   **You see:** the path of the snapshot file.

2. Verify the snapshot. Replace `<snapshot file>`.

   **Not run**

   ```bash
   scripts/home-snapshot verify "<snapshot file>"
   ```

   **You see:** `Snapshot verified.`

3. From `ansible/`, do a dry run, and read each change.

   **Not run**

   ```bash
   ansible-playbook playbooks/apps.yml -l home --tags homebridge --check --diff
   ```

   **You see:** `failed=0`. `homebridge_wrong` lists each plugin that the deploy will install.

> [!WARNING]
> The next command can restart or replace Homebridge.

4. Deploy.

   **Not run**

   ```bash
   ansible-playbook playbooks/apps.yml -l home --tags homebridge
   ```

   **You see:** `failed=0`, and the versions under `homebridge_plugins`.\
   **If not:** go to [Repair](#repair).

## Add a device

1. In the Homebridge web page, open the settings of the plugin.
2. Add the device, and save.
3. Restart Homebridge from the web page.
4. Add the accessory in Apple Home.
5. Take an [encrypted snapshot](../reference/home-assistant.md#encrypted-snapshots).

A deploy keeps the `config.json` that the web page saves. A snapshot holds it, but a template is not a backup of plugins, pairings or settings. To compare the file with the template, see [Change the config from Git](#change-the-config-from-git).

## Add a plugin

Do not install a plugin from the Homebridge web page. The next deploy stops.

1. In `homebridge_plugins`, add the name and the exact version.
2. In [`renovate.json`](../../renovate.json), add the name to the rule that stops the automatic merge of the plugins.
3. [Merge the change to `main`](../reference/changes.md#rules).
4. [Deploy](#set-up).
5. Configure the plugin in the web page.

Renovate finds only a name that starts with `homebridge-`.

### Remove a plugin

1. Remove its settings in the Homebridge web page.
2. Remove it from `homebridge_plugins` and `renovate.json`, and merge the change.
3. Uninstall it. Replace `<plugin>` with its name.

   **Not run**

   ```bash
   ssh -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
     'docker exec homebridge npm uninstall --prefix /homebridge <plugin>'
   ```

> [!WARNING]
> The next command restarts Homebridge.

4. Restart Homebridge.

   **Not run**

   ```bash
   ssh -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" 'docker restart homebridge'
   ```

## Update a plugin

Do not update a plugin from the Homebridge web page. The next deploy puts the version of Git back.

1. Change the version in `homebridge_plugins`, or take the pull request of Renovate.
2. [Merge the change to `main`](../reference/changes.md#rules).
3. [Deploy](#set-up).

A new `homebridge_version` takes effect at the next `site.yml` or `apps.yml` run, which replaces the container. It can change the core. An older image does not bring back an older core: see [Undo](#undo).

## Change the config from Git

A deploy creates `config.json` only when the file is missing, from the [template](../../ansible/roles/apps/homebridge/templates/config.json.j2), the host variables and the [Homebridge secrets](../reference/secrets.md#homebridge-secrets). Keep config and candidate files out of logs and Git.

1. From `ansible/`, render a candidate that only root can read. A dry run writes no file, so this step has none. This step does not restart Homebridge.

   **Not run**

   ```bash
   ansible-playbook playbooks/apps.yml -l home --tags homebridge -e homebridge_render_only=true
   ```

2. Compare the two files.

   **Not run**

   ```bash
   ssh -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
     'sudo cmp -s ~/homebridge/homebridge/config.json ~/homebridge/homebridge/config.json.candidate'
   ```

   **You see:** exit 0 for equal files, 1 for different files. Another code is an error.

3. Remove the candidate.

   **Not run**

   ```bash
   ssh -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
     'sudo rm -f ~/homebridge/homebridge/config.json.candidate'
   ```

If the files differ, change the settings in the web page. To replace the whole file, first copy the changes of the web page to the template, and check the bridge IDs and the PIN privately. The replacement renders again from the current inputs, not from the candidate. Never set the replacement flag in the inventory.

4. Do a dry run of the replacement.

   **Not run**

   ```bash
   ansible-playbook playbooks/apps.yml -l home --tags homebridge -e homebridge_replace_config=true --check --diff
   ```

   This dry run shows only that the file changes, not what changes, because the role hides the values. To check the content, render and compare the candidate, as above.

> [!WARNING]
> The next command replaces `config.json` and can restart Homebridge.

5. Replace the file.

   **Not run**

   ```bash
   ansible-playbook playbooks/apps.yml -l home --tags homebridge -e homebridge_replace_config=true
   ```

## Check

1. List the installed plugins.

   **Not run**

   ```bash
   ssh -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
     'docker exec homebridge npm ls --prefix /homebridge --depth=0'
   ```

   **You see:** each version of `homebridge_plugins`.

2. Open the web page.

   **Not run**

   ```bash
   curl -sS -o /dev/null -w '%{http_code}\n' https://homebridge.home.mrugesh.net/
   ```

   **You see:** `200`.

3. In Apple Home, check that no accessory shows **No Response**.

A healthy container shows only that the web page works. The deploy also checks the bridge ports.

## Repair

| You see | Do this |
| --- | --- |
| `Not in homebridge_plugins: <name>` | [Add the plugin](#add-a-plugin) to Git, or [remove it](#remove-a-plugin). |
| The deploy fails at `Read the Homebridge secrets once for this host` | Unlock 1Password, run the play again, and approve the request. |
| `No value for <name>` | Add the value in 1Password. See [Homebridge secrets](../reference/secrets.md#homebridge-secrets). |
| The deploy fails at `Install the pinned plugins` | Check that the version exists with `npm view <name> version`. Correct it on `main`, then deploy before the next restart time. |
| The deploy stopped after the install | Deploy again before the next restart time. The file `plugin-restart-pending` makes the deploy restart Homebridge. |
| The deploy fails at `Wait for a healthy Homebridge` | Read the [log](#read-the-log). |
| The deploy fails at `Wait for the UI and bridge ports` | In the web page, check the plugin of that bridge. A disabled plugin closes its port. |
| An accessory shows **No Response** | Read the [log](#read-the-log). Do not add the accessory again. |

### Read the log

**Not run**

```bash
ssh -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" 'docker logs --tail 50 homebridge'
```

## Undo

> [!CAUTION]
> Do not add an accessory again to repair a fault. It loses its room, scenes and automations in Apple Home.

Use the first case that fits.

### A plugin version is bad

1. Put the old version in `homebridge_plugins`, and merge the change.
2. [Deploy](#set-up).

### The role is wrong

1. Revert the commit, and merge the revert.
2. [Deploy](#set-up). The plugins stay as installed.

### The core is bad after an image update

1. Revert the change of `homebridge_version`, and merge the revert.
2. [Deploy](#set-up). The core stays at the new version.
3. Install the old core. Replace `<old version>` with the core version that ran before.

   **Not run**

   ```bash
   ssh -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
     'docker exec homebridge npm install --prefix /homebridge --save-exact homebridge@<old version>'
   ```

> [!WARNING]
> The next command restarts Homebridge.

4. Restart Homebridge.

   **Not run**

   ```bash
   ssh -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" 'docker restart homebridge'
   ```

### Pairings or config are lost

Go to [Restore](#restore).

## Restore

> [!CAUTION]
> Never run two copies with the same HomeKit identity. Homebridge is stopped during the restore.

1. Stop Homebridge.

   **Not run**

   ```bash
   ssh -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" 'docker stop homebridge'
   ```

2. Stage the snapshot with the command of [Restore a snapshot](../reference/home-assistant.md#restore-a-snapshot). Use only the `homebridge/homebridge` folder of it.
3. Keep the damaged folder, and put the staged folder in its place.

   **Not run**

   ```bash
   ssh -t -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
     'sudo mv ~/homebridge/homebridge ~/homebridge/homebridge.damaged && sudo mv ~/home-restore/homebridge/homebridge ~/homebridge/homebridge'
   ```

4. In `package.json`, set `homebridge` to the exact core version that ran before.

   **Not run**

   ```bash
   ssh -t -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" \
     'sudo nano ~/homebridge/homebridge/package.json'
   ```

> [!WARNING]
> The next command starts Homebridge. The image installs the plugins at this start.

5. Start Homebridge.

   **Not run**

   ```bash
   ssh -S none -o StrictHostKeyChecking=yes "<SSH user>@<LAN address>" 'docker start homebridge'
   ```

6. [Deploy](#set-up).
7. In Apple Home, check the accessories.
