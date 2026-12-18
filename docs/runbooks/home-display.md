# Home display

**Office, laptop only:** follow the [Office guide](../../apps/apartment-dashboard/README.md#office-on-a-mac) for private setup, Pi installation, pairing, acceptance and withdrawal. The [release procedure](#release-the-lan-gateway) is shared; the read-only deployment below is not.

The editable [Home Assistant dashboard](#work-from-the-mac) remains the fallback. The [Mac monitor](#read-only-mac-monitor) and [Frameo launcher](#frameo) are separate tools. See [how the home display works](../architecture.md#home-display-how-it-works).

## What owns each change?

| Change | Where to make it | What keeps it |
|---|---|---|
| Office service | [Operator-managed Compose on the Pi](../../apps/apartment-dashboard/README.md#install-office-on-the-pi) | Reviewed image and Compose file; private inputs and persistent state on the Pi |
| Home Assistant and Homebridge containers, HA `configuration.yaml` | Ansible roles in `ansible/roles/apps/` | Git and the next play |
| Home Assistant cards, areas, names and integrations | Home Assistant UI or its API | The mounted config directory and encrypted snapshots |
| Apartment display labels, icons, order and pins | [Private Mac editor](../../apps/apartment-dashboard/README.md#edit-a-private-display) | Encrypted source and preferences; publish a new private revision |
| Homebridge settings, plugins and pairings | Homebridge UI; Ansible seeds a missing config | The mounted Homebridge directory and encrypted snapshots |
| Frame startup and recovery | Home display and Android Home settings | Installed app and default Home selection on the frame |
| DNS, buckets and tailnet | OpenTofu | Encrypted remote state |

Don't put the same dashboard under OpenTofu or YAML management. Applying it would undo later UI changes. The public repository holds the layout recipe, not a copy of the household. See [secrets](../reference/secrets.md) and [naming](../reference/home-assistant.md).

## If a name stops working

Keep hostnames in bookmarks and app settings. **Reserved IPs are for recovery only.**

1. Verify the Pi’s reserved address and identity independently. Set `PI_IP` to that address and `PI_USER` to the authorized SSH user. Stop if uncertain.
2. If DNS is down, use `ssh -o StrictHostKeyChecking=yes "${PI_USER:?}@${PI_IP:?}"` with a previously verified host key. Never bypass a missing or changed key.
3. For an HTTPS service, keep its hostname so the certificate and site selection still work. Set `name` to its approved hostname and run this one-off check from the Mac:

   ```sh
   curl --noproxy '*' --resolve "${name:?set the service hostname}:443:${PI_IP:?}" \
     --connect-timeout 5 --max-time 10 --silent --show-error \
     --output /dev/null --write-out 'HTTP %{http_code}\n' "https://${name}/"
   ```

   This overrides DNS for one request only. An HTTP response, including `401` or `403`, means the HTTPS server answered, not that access was granted. If only this check works, check the client's DNS and VPN path. Never use `-k`, accept a certificate warning or save the IP as the dashboard URL.
4. Return to the normal hostname once it works. No router, system DNS or hosts-file change is needed for these checks.

The frame is a client, not the dashboard server. For approved maintenance, read its current address on the frame first. Its Wi-Fi identity can change after a reboot, so an old reservation alone cannot identify it.

## Work from the Mac

For the native Home Assistant dashboard, use the repository root on the LAN. Install `uv`, `jq`, `age` and the 1Password CLI. Verify the scripts’ configured SSH target and host key before use. Set `OP_ACCOUNT` to the approved account and `HA_TOKEN_REF` to a 1Password secret reference, never a token. The dashboard CLI uses the Home Assistant WebSocket API over SSH.

1. Before a change, take a [snapshot](#encrypted-snapshots). Avoid simultaneous UI and CLI edits.
2. Create **Home** once. This leaves the default Overview alone. Running `seed` again keeps the saved dashboard, including UI edits.

   ```sh
   HASS_TOKEN="${HA_TOKEN_REF:?}" op run --account "${OP_ACCOUNT:?}" -- scripts/home-dashboard seed
   ```

3. Open **Home** in Home Assistant. The initial view groups lights by area and skips hidden and disabled entities. Tap a light tile or its icon to switch it. Speakers and weather are informational. Use the pencil to edit cards and **Save**. New devices do not automatically add cards.
4. After saving, take another snapshot. A normal Ansible run does not restore old dashboard or Homebridge settings.

<a id="agent-edits"></a>

### CLI edits

Use the same `HASS_TOKEN=… op run … -- scripts/home-dashboard` command above, replacing `seed` with one of these arguments:

| Arguments | Purpose |
|---|---|
| `preview` | Show whether the seed would create a dashboard or keep the saved one. |
| `status` | Read the revision and counts without names or IDs. Generated sections don't count as saved cards. |
| `show \| jq '[.views[].sections[].cards[].type]'` | Pipe private JSON directly to a local filter. Only print the result you need. |
| `diff <revision> --view now '.max_columns = 2'` | Preview a change by view path, not tab position. Review the fields and candidate revision. |
| `edit <revision> --view now '.max_columns = 2' --approve <candidate>` | After a verified snapshot and approval, apply only the reviewed result. |

Read the current layout first. Have only one editor: the CLI rejects stale revisions and checks again before saving, but HA has no atomic compare-and-swap. It reads the result back. If creation stops after the sidebar entry appears, inspect the entry in the UI before removing an empty entry or adding cards. Never delete a populated dashboard to rerun the seed.

Keep private values out of jq arguments, shell history, logs, terminal transcripts and screenshots. Never edit HA's `.storage` files directly. Use [hass-cli](../reference/home-assistant.md) for device administration. For Homebridge, see [candidate and replacement](../sites/arpigesh.md#homebridge). A candidate is not a merge: reconcile UI changes before any replacement. Don't toggle devices, pair accessories, restart services or install apps without the operator's approval.

## Read-only Mac monitor

For live readings without controls, use Bun, a [built dashboard](../../apps/apartment-dashboard/README.md#run-on-macos) and the [Mac settings](#work-from-the-mac). Set `PI_HOST` to the verified SSH target and `work` to the encrypted directory containing `illustration.json` outside the checkout (mode `0700`).

```sh
cd apps/apartment-dashboard
HASS_TOKEN="${HA_TOKEN_REF:?}" op run --account "${OP_ACCOUNT:?}" -- .venv/bin/python -m scripts.monitor "${PI_HOST:?}" "${work:?}"
```

A temporary file opens in your browser. **Read only** means connected; **Offline · last known** means the readings may be stale. Restart the monitor after renaming or adding devices. Stop with Ctrl-C or let it expire after one hour. Close the tab afterwards. Never share the file.

## Frameo

Install Android platform tools on the Mac. For the optional light preview, use the [Mac settings](#work-from-the-mac).

1. Keep the frame powered and join the home Wi-Fi. [Frameo’s ADB instructions](https://support.frameo.com/hc/en-us/articles/6126183308434--How-to-Enable-ADB-on-Your-Frame) require opting into the beta program in **Settings → About**, then enabling **ADB Access**. Leave photo transfer off.
2. Confirm the address on the frame under **Settings → Wi-Fi**. On models that advertise `_adb._tcp` on port 5555, use the following from the Mac. Do not commit the address, serial or ADB service name. Never connect to an unidentified device.

   ```sh
   export ANDROID_SERIAL='<frame-ip>:5555'
   scripts/home-frame connect
   ```

3. Leave **About** open. `connect` preserves an existing session and waits up to a minute for authorization (GNU coreutils). Accept Frameo’s warning if shown; an Android prompt may never appear. If still unauthorized, switch **ADB Access** off and on once and rerun `connect`. Only `Authorized Frameo device` confirms shell access and the Frameo package. For USB, unset `ANDROID_SERIAL`, connect one frame and run `scripts/home-frame inspect`.

After a power cycle, check the address again. The Wi-Fi MAC can change, so a router reservation may not follow the frame. ADB is for maintenance, not automatic startup.

### Offline launcher trial

With JDK 17, `ANDROID_HOME` pointing to Android SDK platform 34 and Build Tools 34.0.0, and the [display dependencies](../../apps/apartment-dashboard/README.md), build an unsigned trial from the repo root:

```sh
trial=$(mktemp -d)
(cd apps/apartment-dashboard && .venv/bin/python -m scripts.display_offline --fictional "$trial/display.html") &&
  FRAME_DISPLAY_HTML="$trial/display.html" apps/frame-launcher/build
```

This produces `apps/frame-launcher/out/frame-unsigned.apk`. Only use the fictional page. Check the digest and permissions before requesting signing approval. Installation requires separate approval. Keep signing keys outside the checkout.

For the first installation only, create the signing identity with `scripts/home-frame-sign init`. Never recreate it for an update. Run `scripts/home-frame-sign check-digest UNSIGNED_APK REVIEWED_SHA256` using the exact hash from review, not a hash computed at signing time. This doesn't access the vault.

Only after approval, replace `check-digest` with `sign`. This reads the same identity from 1Password and writes a new `out/frame-<unsigned-sha256>.apk` without replacing the recovery copy. Record the **signed** digest for installation review. Signing does not install the app.

The offline display uses fictional readings and no network permission. The top-right button returns to recovery. **Switch to Coming soon** keeps the native screen on subsequent launches; **Switch to offline display** reverses it. **Open Frameo** opens the stock app once without changing the default.

**Brightness** adjusts the screen independently of the lights. Settings are saved on the frame. **Auto** dims during quiet hours and blanks the screen after 90 seconds of inactivity. **Normal** and **Dim** override the schedule until you select **Auto** again. **Sleep** shows black at minimum brightness; it does not power off the LCD. Tap once to wake dimly, then use **Recovery** for the original menu.

Before changing Home, check **Open Frameo** and **Home app**. Leave Frameo enabled. Choose **Allow Home selection** and confirm, then tap **Home app → Home display**. Android may clear the old default as soon as the new option appears. Finish the selection before powering down.

When Home display starts as Home, tap **Stay in recovery** within three seconds to skip the viewer. To go back permanently, choose **Withdraw from Home** and confirm. Check that **Home app** is Frameo before uninstalling anything. Wait at least 30 seconds after changing the default before shutting down.

If the Frameo logo stays on screen after Android has booted, reconnect to the current confirmed address. With an authorized shell, open Frameo once to clear its startup screen, then press Home:

```sh
adb shell am start -a android.intent.action.MAIN -c android.intent.category.HOME -p net.frameo.frame
# Wait until the logo is gone.
scripts/home-frame home
```

### Frame preview with light controls

Use this only on trusted Wi-Fi. Legacy ADB on port 5555 is authenticated but **not encrypted**. It carries household status, not Home Assistant credentials. Do not forward the port through a router. The frame needs the built-in Chromium WebView Shell. Install Google Chrome on the Mac. With the same `ANDROID_SERIAL` set, run:

```sh
HASS_TOKEN="${HA_TOKEN_REF:?}" op run --account "${OP_ACCOUNT:?}" -- scripts/home-preview
```

This preview does not start at boot. The Mac sends an image of the saved dashboard every ten seconds. Anyone at the frame can switch available lights set to **Toggle** without confirmation. If a change isn't confirmed, check the light before trying again. Keep private cards off this view and don't sign in through WebView Shell.

Leave the Mac awake and the process running. If you edit the layout, restart the preview to pick up the saved view. Stop with Ctrl-C, then run `scripts/home-frame home` to open the current Android Home app (normally Frameo). Disconnect with `adb disconnect "$ANDROID_SERIAL"` and turn off ADB Access on the frame when finished. Disconnecting alone leaves the listener enabled.

## Encrypted snapshots

On the Mac, run `scripts/home-snapshot init` **once**. It creates a new age identity in 1Password. Never replace it: old snapshots need that key. Then run:

```sh
file=$(scripts/home-snapshot snapshot) && scripts/home-snapshot verify "$file"
```

The SSH stream goes directly into age. Verification decrypts in memory and checks the archive, including Homebridge pairing data. The snapshot includes credentials. Keep only verified ciphertext outside the checkout and retain access to the vault.

These are on-demand live config copies, not a scheduled backup or a transaction across services. They exclude recorder history, logs, old backups and installed plugin dependencies. They do not cover Frameo photos, Apple Home automations or loss of the Mac. Keep normal recovery backups too.

## Install the permanent display

**Optional read-only LAN gateway, not Office.** This procedure covers host staging, a relay, DNS, certificates and HTTPS with HA embedding. Viewers cannot edit the layout or send commands.

1. **Verify the [read-only release](#release-the-lan-gateway).** Require parent-origin and bounded cookie support for embedding, verified provenance and a successful anonymous digest pull. Publication does not approve deployment.
2. **Review the two names and clients.** Use `display.<zone>` and `ha.<zone>` under the same `lan.<domain>`. This path assumes two separately approved [Cloudflare](../reference/cloudflare.md) **DNS-only** A records pointing to the Pi’s reserved LAN IPv4. No Cloudflare proxy, wildcard, AAAA, public listener, inbound challenge or port forwarding. Public DNS discloses the names and private address; public certificates also disclose names in transparency logs. Obtain approval for both disclosures. These plays do not create DNS records.
3. **Check ordinary resolution** on each intended phone and laptop. Rebinding protection, encrypted DNS or VPN policy may block private answers. Stop on wrong answers or source addresses; don't bypass protections. Local DNS is deferred. Internet DNS and time are assumed; names may fail offline and a cold boot may wait for synchronization. Preserve the existing SSH name, direct HA admin route and [recovery path](#if-a-name-stops-working).
4. **Before live changes**, approve the exact target and scope, verify the SSH host key and a fresh [encrypted snapshot](#encrypted-snapshots). Back up the display inputs, selections, issuer state and viewer state separately on encrypted storage. Require Docker with Compose on ARM64, enabled boot services, synchronized `systemd-timesyncd` and HA Container reachable on `127.0.0.1:8123`. Verify a dedicated local-only `system-read-only` account; ordinary non-admin access is not read-only. Never reuse an admin token. Only the gateway needs the feed token at runtime.

### Select and apply each stage

**Read-only LAN deployment only.** Office does not use these plays.

[Build the private layout](../../apps/apartment-dashboard/README.md#edit-a-private-display), then [select the release](#select-a-build). Keep separate owner-only YAML files on encrypted storage outside Git. Use absolute paths, directories `0700`, files `0600`, no links. Never put credentials, codes or household details in arguments, output or transcripts.

From the repository root set `INVENTORY` to the approved SSH inventory, `TARGET` to one exact alias and `HOST_VARS`, `SELECTION`, `CERT_VARS` and `EDGE_VARS` to the respective private file paths below. Omit approval to plan; do not use `--check`. Certificate and edge plans run locally. Host and gateway plans require SSH permission; the host plan also reads the local private inputs.

```sh
export ANSIBLE_CONFIG="$PWD/ansible/ansible.cfg"
display_play() {
  local stage=$1 vars=$2
  shift 2
  ansible/.venv/bin/ansible-playbook -i "${INVENTORY:?}" \
    "ansible/playbooks/display-${stage:?}.yml" --limit "${TARGET:?}" -e "@${vars:?}" "$@"
}
gateway() { display_play gateway "${SELECTION:?}" "$@"; }
```

| Stage | Plan with the stage's private file | Approval variable |
|---|---|---|
| 1. [Host](../../ansible/playbooks/display-host.yml) | `display_play host "$HOST_VARS"` | `display_host_approve` |
| 2. [Gateway](../../ansible/playbooks/display-gateway.yml) | `gateway` | `gateway_approve` |
| 3. [Certificates](../../ansible/playbooks/display-certs.yml) | `display_play certs "$CERT_VARS"` | `display_certs_approve` |
| 4. HA proxy trust | [HA administrator](#enable-https-and-the-ha-webpage) | Separate restart approval |
| 5. [HTTPS proxy](../../ansible/playbooks/display-edge.yml) | `display_play edge "$EDGE_VARS"` | `edge_approve` |

Plan, review and apply **one stage at a time**. For example, after approval of the host plan set `APPROVAL` to its digest and run `display_play host "$HOST_VARS" -e "display_host_approve=${APPROVAL:?}"`. For each later play use its own command, approval variable and newly approved digest. Never store approvals in the files. Replan on drift or interruption.

**Host.** Set `display_host_operation: provision`, `display_host_package` to the new package directory and `display_host_token` to the separate token file. Copy `gateway_revision` and `gateway_timesync_uid` from the selection. Provision adds missing files and rejects conflicts. Start with fresh LAN viewer state; do not import SQLite from the Python viewer. Keep `/var/lib/display/state` and both private packages across upgrades.

At boot, tmpfiles prepares `/run/lan` and systemd listens on the [HA socket](../../apps/apartment-dashboard/gateway/display-ha.socket). The [relay](../../apps/apartment-dashboard/gateway/display-ha.service) starts on demand and forwards only to HA loopback. The [gateway](../../apps/apartment-dashboard/gateway/compose.yaml) has no IP network. It reads HA via `/run/display-ha/ha.sock` and serves `/run/lan/display.sock`. [Promote the gateway](#plan-switch-or-recover) before opening HTTPS. Docker restarts a promoted gateway unless explicitly stopped. It waits up to 60 seconds for a missing clock marker before exiting for retry. If unavailable, check time sync, marker ownership, socket and feed; never manufacture a marker.

### Bootstrap and renew HTTPS

Set `display_certs` to a mapping with `zone: lan.<domain>` matching the selection. Require host Python 3.11+ with `cryptography`, OpenSSL, Docker, root-owned `/var/lib/display-issuer` (`0700`) and one of these **existing** issuance arrangements:

- **External renewal:** the approved issuer maintains separate full chains `<fqdn>.crt` and matching unencrypted `<fqdn>.key` for both names in `/var/lib/display-issuer/certificates/`. Use root-only directories `0700` and files `0600`. The display timer checks and installs results; it cannot renew external inputs.
- **Delegated DNS-01:** proceed only with an approved, already established, dedicated deSEC validation zone. Verify deSEC’s authoritative NS records and a working DNSSEC chain of trust ([terms §4](https://desec.io/terms/)). Signup alone is insufficient; [new `dedyn.io` registrations are suspended](https://desec.io/faq/#dyndns-deleted). Stop if no eligible zone is available. Set `display_certs.lego.email` to the registered lowercase address and `display_certs.lego.lego_sha256` to the binary digest below.

  1. Verify the immutable [lego v5.10.3 Linux ARM64 release](https://github.com/go-acme/lego/releases/tag/v5.10.3), SLSA provenance and archive checksum. Install `/usr/local/bin/lego` as root (`0755`); verify the **extracted binary** SHA-256 `41c64e9b444072428a1bf39575262116708fcd65408ea4f67c995875f805262b` before use.
  2. Check public authority, CAA and record conflicts first. Delegate only `_acme-challenge.display.<zone>` and `_acme-challenge.ha.<zone>` by DNS-only CNAME to two separate, unused sibling labels in a dedicated deSEC zone. Verify both public chains and empty TXT targets. These delegations also permit wildcard validation beneath each host; review that risk before proceeding.
  3. On a dedicated deSEC account, verify a [default-deny token policy](https://desec.readthedocs.io/en/latest/auth/tokens.html) with exactly two write exceptions, one per target (exact zone, subname and `TXT`). Disable domain creation/deletion and token management. Stop if broader rights are required. Deliver only this token over the verified SSH channel via stdin, never arguments or logs, to root-only `/etc/display-issuer/desec-token` (`0600`, parent `0700`). No parent-zone credentials on the Pi or issuer secrets in containers.
  4. **Fresh state only:** after separate approval to register and explicit acceptance of the current Let's Encrypt terms, run [account registration](https://github.com/go-acme/lego/blob/v5.10.3/cmd/cmd_accounts_register.go) once as root with the approved lowercase address in `email`. No DNS token or certificate order is needed.

     ```sh
     umask 077
     env -i PATH=/usr/bin:/bin /usr/local/bin/lego accounts register \
       --path /var/lib/display-issuer --email "${email:?}" \
       --server https://acme-v02.api.letsencrypt.org/directory --accept-tos
     ```

  5. Under `/var/lib/display-issuer/accounts/acme-v02.api.letsencrypt.org/<email>/`, require [account.json and its nonempty sibling `<email>.key`](https://github.com/go-acme/lego/blob/v5.10.3/cmd/internal/storage/storage_accounts.go), root-only (`0700` directories, `0600` files), no links. Manually confirm `origin` is `command` for this bootstrap; the installer does not check it. Verify `id` and `email` match the address, `server` matches the directory above, `registration.status` is `valid` and `registration.accountURL` identifies the production account. Stop on unexpected state.

  6. Require a nonempty account `keyType`. If `certificates/` exists, require root-only `0700` and, per name, either no files or the complete `<fqdn>.crt`, `.key` and `.json` set (optional `.issuer.crt`), all root-only `0600`. Preserve the whole set for rollback.

  Keep the service the sole TXT writer. It uses [`DESEC_TOKEN_FILE`](https://github.com/go-acme/lego/blob/v5.10.3/providers/dns/desec/desec.go) and noninteractive `lego run` per exact name, with `--force-cert-domains` to exclude old SANs and `--no-random-sleep` because the timer staggers runs. No registration, terms acceptance, wildcard or combined order. [Renewal](https://github.com/go-acme/lego/blob/v5.10.3/cmd/cmd_run_renew.go) follows CA guidance (ARI), otherwise roughly one-third lifetime remaining (half for certificates up to ten days). After each challenge, independently check both authoritative TXT targets are empty. Success does not prove cleanup: [lego only warns on removal failure](https://github.com/go-acme/lego/blob/v5.10.3/challenge/resolver/prober.go#L232-L244).

  To retire delegation under approval, stop the timer, let any active challenge finish, revoke the token and remove both challenge CNAMEs before releasing the validation zone. Retain account and certificate state for recovery.

Apply the certificate plan **before** starting Caddy. The [installer](../../ansible/roles/services/display_certs/files/certificates.py) checks each exact name, key, chain and expiry, switches both together and reloads Caddy only if running. Caddy reads the deployed pair under `/var/lib/display/certs/`, not the issuer directory. Check the initial `display-certs.service` result and `display-certs.timer` schedule. Monitor twice-daily runs and served expiry for both names; failed issuance or seven days or less remaining needs immediate attention.

On reload failure the installer attempts to restore the previous pair and reload it. If interrupted, rerun the service under approval to reconcile the pending switch. To revert, restore known-good issuer inputs with more than seven days left and rerun the service. Recheck both HTTPS names; stop on any mismatch or trust failure.

### Enable HTTPS and the HA Webpage

1. Keep the direct admin route open. With restart approval, in [HA → Settings → System → Network → HTTP server](https://www.home-assistant.io/integrations/http/#reverse-proxies), enable **Trust X-Forwarded-For** and set **Trusted proxies** to `127.0.0.1` only, the actual source of host-network Caddy. Stop on conflicting proxy requirements. Do not trust the LAN, clients, container networks or Cloudflare. Leave port, listeners, CORS, IP bans and framing protection alone. **Save restarts HA. An administrator must confirm within five minutes of restart** or HA reverts. Check direct access and native Home before confirming. Never edit `.storage`.
2. Set `edge_operation: deploy`, `gateway_origin` and `gateway_ha_origin` from the selection, and `lan_inventory` to a separate private file in [this format](../../ansible/tests/lan/display-edge-inventory.yml). Use `lan.mode: display-edge`, the matching `lan.zone`, exact Pi LAN IPv4 in `lan.address`, and explicit non-overlapping private IPv4 CIDRs in `lan.clients.restricted` for **both** routes. Prefer verified client `/32`s. Require free TCP 443 and the [pinned stock ARM64 Caddy image](../../ansible/roles/services/lan/files/compose.yaml) staged locally; the play does not pull it. Plan and apply. [Caddy](../../ansible/roles/services/lan/templates/Caddyfile.j2) binds only that IPv4, rejects spoofed forwarding headers and routes HA to loopback, not the viewer socket.
3. On each approved browser profile [pair the display directly](../../apps/apartment-dashboard/README.md#protected-read-only-viewer) over HTTPS. Then sign in at the exact HA HTTPS origin in **the same profile**. HA login does not grant viewer access. Go to **Settings → Dashboards → Add dashboard → [Webpage](https://www.home-assistant.io/dashboards/dashboards/#webpage-dashboard)**. Set the page URL to the display origin followed by `/`, with no credentials, code or query. Add it to the sidebar once. Keep the [sandbox](https://www.home-assistant.io/dashboards/iframe/#yaml-configuration) enabled and top navigation off. Keep native Home for editing and fallback.
4. Verify direct and sidebar views on each phone and laptop: trusted HTTPS, correct lights only, fresh readings after an external change, stale indication and recovery on feed loss, browser reopen and revocation. Verify unpaired denial, wrong parent, disallowed source and IPv6 denial, then restart behavior during approved maintenance. A healthy container is not browser evidence. If embedding fails, reopen the direct URL, check pairing and both origins. Never weaken browser security or publish private files via `/local/`.

**Undo in reverse order.** Remove only the added Webpage in the UI. Plan and approve `edge_operation: withdraw` against the exact current policy before replacing it or restoring retained edge inputs. This closes the proxy, not the gateway, HA or certificate timer. Restore prior HA settings through the same restart and confirmation process. For a full shutdown, separately stop and disable the renewal timer, revoke viewers and follow [gateway withdrawal](#withdraw-a-first-installation-offline) where eligible. Only after edge and gateway removal, disable and stop `display-ha.socket`, stop `display-ha.service`, remove only the reviewed display units and `/etc/tmpfiles.d/display-lan.conf`, then reload systemd. Retain data; DNS, credentials and issuer retirement require separate review.

## Release the LAN gateway

**Shared publication steps only.** The workflow automatically runs offline fixtures. Obtain fresh approval for these checks and the public release before dispatch; never skip safeguards. For Office, after verifying anonymous access, return to [private setup](../../apps/apartment-dashboard/README.md#prepare-a-future-office-installation). Build selection, switching and withdrawal below apply only to the read-only LAN deployment.

The **image is public; the dashboard stays private**. The `scratch` image runs a single static Rust binary as a non-root user. Keep household data, artwork, runtime settings, tokens and GitHub credentials out of the build context, layers, logs and artifacts. Normal CI never publishes. A release does not deploy anything.

### Review and publish

1. Before **every dispatch or retry**, independently check that the reviewed, signed commit is still the tip of protected `main` in `raisedadead/homelab`. A rerun keeps the original event SHA. Review the [workflow](../../.github/workflows/gateway-release.yml) and build inputs. Confirm the destination is `ghcr.io/raisedadead/apartment-gateway`. If it exists, review the package and writers below first. Get approval for that source, destination and a new version.
2. In GitHub, choose **Actions → Gateway release → Run workflow**. Select **main**. Enter an unused **version** (no `v`) and the independently reviewed commit as **source** (all 40 lowercase hex digits). Run the workflow. It checks both inputs before building and stops if `main` no longer matches `source`. If the branch moved, review and approve the new commit before trying again.
3. The GitHub-hosted `ubuntu-24.04-arm` runner builds once and smoke-tests the network-isolated ARM64 image with synthetic data. Require a healthy gateway, denial of anonymous reads and working viewer commands. Trivy checks for secrets, end-of-life software and vulnerabilities with a current database. Its SPDX software bill of materials (SBOM) must identify the required Rust dependencies at their locked versions. An empty inventory is a failure. Do not ignore findings. Only after a pass does the workflow push that same image with the version and `sha-<full commit>` tags using GitHub's built-in `GITHUB_TOKEN`. It uploads the SBOM and creates a GitHub provenance attestation for the pushed manifest digest.
4. Require a successful run, review the SBOM and match the attested digest to the package version. Both tags must identify the same single ARM64 manifest. A tag or a push from a failed run is not a release. Never use a local publisher, signing key, extra account or personal access token.

**If publication stops:** the workflow refuses to reuse either tag. Check both the version and `sha-<full commit>` tags. Retry the approved release manually only if neither exists and `main` still points to the reviewed commit. If either exists, treat the failed run as incomplete. Do not deploy it, delete or overwrite tags, or try to repair the release. Review and approve a new commit on protected `main` and dispatch a fresh version.

### Review the personal package and its writers

With approval, sign in as the owner and open **Your profile → Packages → apartment-gateway**. Check actual visibility and the `raisedadead/homelab` source link. **Private** is the [documented first-push default](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry#pushing-container-images), not a guarantee. Never seed the package manually.

1. Review **all versions**, including untagged entries, and their contents. Match each image to an approved release. Count an extra index and bundle as attestation metadata only if the index points to that bundle manifest and the bundle names the release digest as its subject. Stop on unknown images, unexplained entries or private material.
2. Open **Package settings → Manage access**. Check **Inherit access from source repository**. If inherited, verify the source and effective inherited rights; otherwise inspect the direct grants. Only the owner may have human **Write** or **Admin** access. Repository writers alone do not prove package permissions. Do not toggle inheritance: enabling it overwrites existing permissions.
3. Under **Package settings → Manage Actions access**, verify that only `raisedadead/homelab` has **Write** or **Admin**. Stop on unexpected or unverifiable access. Do not add grants, create tokens or sign in to the registry.
4. If already **Public**, skip the switch. If private, only with separate approval use **Package settings → Danger Zone → Change visibility → Public**. Type the package name and confirm. **[This cannot be reversed](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility#configuring-visibility-of-packages-for-your-personal-account).** Future pushes are public immediately.

For each release, with approval, use a disposable Docker host with no cached copy, registry login or credential helper. Set `IMAGE` to the full `image` reference from the successful run summary. Use `docker pull --platform linux/arm64 "${IMAGE:?}"` and compare the returned digest with the attested digest. If the anonymous pull fails or the digest differs, stop. Do not sign in or switch to a tag.

### Select a build

**Read-only LAN gateway only.** Office uses [its own Compose file and recovery steps](../../apps/apartment-dashboard/README.md#install-office-on-the-pi).

Copy the run summary's `gateway_build` mapping into a private selection file on encrypted storage outside Git. It has exactly two fields:

- `image`: `ghcr.io/raisedadead/apartment-gateway@sha256:` followed by the 64 lowercase hex digits of the **manifest** digest, not a local image ID.
- `source`: the independently reviewed Git commit, all 40 lowercase hex digits.

Add these fields alongside `gateway_build`:

| Field | Value |
| --- | --- |
| `gateway_operation` | `deploy` |
| `gateway_origin` | `https://display.<zone>` |
| `gateway_ha_origin` | `https://ha.<zone>` for the permanent two-host edge; omit for standalone-only gateway policy |
| `gateway_revision` | Full `revision` from the verified private lights-only package, not the image digest |
| `gateway_timesync_uid` | Verified numeric `systemd-timesync` owner of `/run/systemd/timesync/synchronized` on this host; neither root nor UID 10001 |

Use lowercase DNS names, no port, trailing slash, path or wildcard. Only the exact distinct HTTPS sibling can frame the paired page. Never set a parent for a standalone-only release. Retain both selections including their parent policy and Compose hashes, images and private revisions.

### Plan, switch or recover

After [host provisioning](#select-and-apply-each-stage), run `gateway` with the selected file. Deploy planning stages a temporary Compose definition, not an image. It does not contact GitHub, read the feed token or switch services. Record the plan's Compose hash with the selection. After approval only, run `gateway -e "gateway_approve=${APPROVAL:?}"` with that exact plan digest.

For **deploy** only, the Mac needs a current [GitHub CLI](https://cli.github.com/manual/gh_attestation_verify). Its existing GitHub login is for querying attestations, not registry access. Before staging, the controller verifies the exact image and commit against GitHub's attestation from `raisedadead/homelab/.github/workflows/gateway-release.yml` on `refs/heads/main`, rejecting self-hosted runners. If verification fails, stop. The Pi receives only the image reference for staging and pulls anonymously by digest with a clean Docker configuration. No registry credentials or 1Password access are needed.

The gateway briefly restarts. A new build must deny anonymous reads, pair a temporary viewer, reject replay, receive an HA snapshot and revoke the viewer. A failed switch attempts to restore the previous service, or stops the failed first installation. If recovery fails, inspect the host before retrying.

If the controller loses power or disconnects, run a fresh plan. A `pending` fingerprint means the switch was interrupted. An unverified candidate cannot automatically restart. **Recover and rollback** use retained host state and the saved selection, without contacting GitHub or pulling images.

**Token rotation:** resolve any pending switch first. With the current package, plan and approve `display_host_operation: rotate` using the replacement token file. The existing container still mounts the old file. Plan and approve `gateway_operation: recreate` with the exact current selection and recorded `gateway_compose_sha256`; repeating a healthy deploy won't remount it. Recreation checks the container and installed token file identity, uses the retained image and requires a fresh HA feed. Verify readings before retiring the old token. On failure, release recovery does not restore the token. Separately rotate to a working token and replan recreation.

To **recover offline**, use the **current** saved selection and its recorded `gateway_compose_sha256`, not the previous release. Set `gateway_operation: recover`, review `current` and `pending`, then approve that new plan. This restores the last committed service even during the first upgrade, when no previous version exists. If the first installation was interrupted (`current: none`), use the pending selection instead. Recovery then removes only that uncommitted trial. It never promotes a build or needs GitHub, the vault or a live feed. If the container doesn't match, inspect it rather than removing it by name.

For offline rollback, select the **previous** saved file, change `gateway_operation` to `rollback` and set `gateway_compose_sha256` to its recorded Compose hash. Plan and approve again. No GitHub, vault or live feed is needed. Do not prune retained images or restore an old viewer database. Changes to the package, display origin or HA parent policy require pairing again, even after rollback.

### Withdraw a first installation offline

Use `gateway_operation: withdraw` only after a successful first promotion, with **no previous or pending selection**. First withdraw the HTTPS proxy and revoke paired viewers separately. Stopping the gateway does not revoke them.

Use the exact **current** saved selection and its recorded `gateway_compose_sha256`. Run `gateway`. The plan reads Docker on the target and binds approval to the exact container ID, current selection and Compose hash. Stop on any mismatch; never remove a container by name. After review and approval, run `gateway -e "gateway_approve=${APPROVAL:?}"`.

Withdrawal disables automatic restart and records the installation as a pending first trial before removing the container. If interrupted, check the new plan’s state:

- If `current` is still set, replan `withdraw`.
- If `current: none` and `pending` is set, plan `recover` with the same selection and Compose hash.

Review and approve the fresh plan before continuing. Neither operation revokes viewers. Verify the gateway is stopped and cannot restart automatically.

Withdrawal needs no GitHub, pull or live feed. Retain viewer state, private revisions, images and the saved selection. This is not a general uninstall and does not tear down DNS, TLS, network policy, the proxy or the HA relay.

## Restore a snapshot

Stage the data separately; never overwrite a running installation. Set `file` to the encrypted archive, `PI_HOST` to the verified replacement SSH target, `OP_ACCOUNT` to the approved account and `AGE_KEY_REF` to the secret reference for the original age identity. After `scripts/home-snapshot verify "${file:?}"` succeeds, run:

```sh
set -o pipefail
op read --account "${OP_ACCOUNT:?}" "${AGE_KEY_REF:?}" |
  age -d -i - "$file" |
  ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes "${PI_HOST:?}" \
    'umask 077 && mkdir "$HOME/home-restore" && sudo -n tar -xzpf - --numeric-owner -C "$HOME/home-restore" 2>/dev/null'
```

If the pipeline fails, do not use the staged files. On the replacement host, keep both containers stopped. Keep the old directories for rollback, replace the Home Assistant and Homebridge config mounts with the corresponding staged directories preserving permissions, and restore plugin dependencies from the saved package manifest. Never run two copies with the same HomeKit identity. Follow [bootstrap](bootstrap.md#deploy-the-apps) without a config replacement. Check the dashboard revision, UI settings and pairings before retiring the old copy.
