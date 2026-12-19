# Apartment dashboard

The dashboard offers standalone LAN HTTPS controls for all rooms in an approved display package, or a separate Office-only workflow over SSH. The [read-only viewer](#protected-read-only-viewer) cannot send light commands. The editable [Home Assistant dashboard](../../docs/runbooks/home-display.md#work-from-the-mac) remains a separate fallback. Homebridge and Apple Home stay in place.

## All-room controls on the LAN

**Operator only, after separate approval of the installation, LAN access and viewers.** Use [control.compose.yaml](gateway/control.compose.yaml) with a verified ARM64 release that supports `control`. This is not the Office or read-only installation.

1. Stage the approved immutable **live v1** package and a private `control.json` using the [mapping contract](gateway/src/office/scope.rs). Its `rooms` array needs exactly one `{ "room": …, "area": … }` entry per package room, including rooms without pins. Use the exact package room ID and a distinct, independently verified HA `area_id` for each; never infer IDs from labels. Review every bound light, including unplaced lights, against its HA registry record and effective area. Keep the package and mapping out of Git.
2. Use a dedicated local-only, non-owner, non-admin HA account with the needed registry access and light permissions. Its token may authorize more than the dashboard does; the gateway limits the targets. Keep it in the server-only `/run/private/token` file, not in Caddy, browsers, environment variables or logs. The gateway uses host networking to reach HA on IPv4 loopback, not to serve the dashboard. Pre-create the private Compose mounts with owner `10001:10001`, directories `0700` and input files `0400`; keep `/state` persistent and writable by the gateway and the socket directory writable, both separate from other installations. Before Docker starts the gateway, the host must provide the `/run/systemd/timesync` directory and `TIMESYNC_UID` must match the verified numeric owner of its `synchronized` marker, which the gateway waits for on every boot. With synchronized clocks and the verified image staged locally, set `CONTROL_IMAGE_SHA256` to the manifest digest without its prefix, `CONTROL_REVISION` to the approved package digest and `CONTROL_ORIGIN` to the exact `https://` origin (lowercase DNS name, default port, no path or trailing slash). Start with `docker compose -f control.compose.yaml up -d --pull never --no-build --wait`. Its `control-health` check probes the private socket only, not Caddy, HA or any light.
3. Run Caddy in a **separate LAN-only project**. Serve only the exact HTTPS hostname to the approved LAN clients, with no public listener or forwarded port. Mount only the private socket directory read-only for the upstream `unix//run/lan/display.sock`; run Caddy as `10001:10001` to reach the `0600` socket without relaxing its permissions. Proxy plain HTTP/1.1 upstream with the exact `Host` and original `Origin`, passing through pairing headers, cookies and the WebSocket upgrade on `/control`. Reject client-supplied forwarding headers and do not log requests. Install and trust the private CA certificate on each viewer device or browser as required; never bypass certificate errors or distribute the CA private key.
4. Open the exact HTTPS URL directly; HA Webpage and all other framing are denied. Follow the [per-browser pairing commands](#protected-read-only-viewer) with `CONTAINER=apartment-control`: one opaque viewer ID per browser profile, a one-use code valid for five minutes, and a grant of at most 30 days. Only a paired browser can view or control lights. Access also ends after 12 hours idle. Use `status` to inspect grants and `revoke` to cancel a viewer’s pending code and session; closing the tab does not revoke either. Pair again after an origin, package or mapping change.

Choose a room from the floor plan. Tap a light pin or list entry to open its controls, or hold a pin for at least half a second and release to toggle its light. Use individual power or room power for available lights; turn a light on before adjusting supported brightness, white temperature (Kelvin) or RGB. Speakers are not included. Stale or unavailable does not mean off: check fresh readings and room results, especially after a reconnect. An acknowledgement does not confirm the light changed.

## Office on a Mac

**Requires a verified release with Office support.** A read-only image cannot control lights.

**How to use Office:** Tap a light on the Atlas floor plan or its name in the list to open its controls. To switch a light on or off without opening the card, hold its map pin for at least half a second, then release.

- Stale or unavailable does not mean off. Turn the light on before adjusting brightness, white temperature (Kelvin) or RGB. The dimmer stays in place when off. Its fill shows the reported colour when available.
- Choose Light, Dark or Auto. The header shows local time and date. While connected, it also shows current conditions and temperature if exactly one visible, enabled Home Assistant Met source provides a valid reading. Tap **Back to screensaver** or wait 90 seconds without interacting to return to the Daylight clock.
- The room power button is centred below the light list and targets available lights only. Check which changed, which were already in the requested state and which remain unconfirmed. Acknowledgement alone is not proof. After Home Assistant reconnects, commands must not replay. Check fresh readings before acting again.

### Prepare a future Office installation

Follow the [public GHCR release procedure](../../docs/runbooks/home-display.md#release-the-lan-gateway). Verify the signed source, GitHub build attestation, ARM64 manifest digest, anonymous pull and matching Compose file. Publication grants no access to the Pi or Home Assistant (HA).

**Private setup requires separate permission.** Agree on the Pi, laptop, devices, access duration, verified encrypted backups and rollback. Keep inputs and backups outside Git. Leave any existing read-only installation, relay, credentials and state untouched.

1. Verify the original signed, immutable **live v1 package** and revision, not a preview, edited subset or newly inferred mapping. Review the plan artwork too: the paired laptop sees the drawing. Confirm every light in the selected room, including unplaced lights, against approved HA registry records. Exclude groups, virtual targets and ambiguous identities. Stop on any unexpected membership.
2. On the Mac run `.venv/bin/python -B -m scripts.office_scope` from here. Enter the absolute package directory, approved revision, exact case-sensitive package room label, independently verified HA `area_id`, then a new absolute `office.json` path in a separate `0700` directory outside Git. These are private prompts. **The package room key is not the HA area ID.** Use the actual area registry record and verify each entity's area override or, if absent, its device's area. Never guess from a name. Check the resulting light count and approve the exact policy file.
3. **Omit the speaker** unless separately verified; the lights package does not establish its identity. For status only, `--speaker` adds prompts for the lowercase SHA-256 of the exact HA entity registry entry’s `id` (UTF-8, no newline; not `entity_id`, `unique_id` or device ID) and a display label. Verify the individual media player and its effective area first. The selector does not look up devices.
4. Use a new, dedicated **local-only, non-owner, non-admin** HA user with permission to read the required registries and control the approved lights. Verify the account settings at issuance. The read-only token cannot control lights; never supply an administrator token. A normal HA user's token may authorize more than Office: the gateway enforces the narrower scope, not the token. Approve that risk explicitly. Provision the credential directly into a private file, never in arguments, Compose variables, browser storage, Git or logs.

### Install Office on the Pi

**Operator only, after approval of the exact installation and automatic restart.** Stage the verified image by manifest digest in the Pi’s local Docker Engine. Require Linux ARM64, boot-enabled Docker, Compose v2, synchronized clocks, HA on `127.0.0.1:8123`, a free `127.0.0.1:47821` and no conflicting `apartment-office` container or project. [Host networking](https://docs.docker.com/engine/network/drivers/host/) shares the Pi network namespace; the binary must bind only loopback. No published ports, proxy, DNS changes, certificates or relay are needed.

Under `/var/lib/apartment-office/` pre-create an independent `package/` copy of the verified package, `office.json`, `token` and an empty persistent `state/`. Use owner `10001:10001`, directories `0700`, input files `0400`, no links. Only `state/` is writable. Keep encrypted backups separate. Never share or restore a previous viewer database to roll back.

For a **separately approved installation only**, on the Pi from the directory containing [office.compose.yaml](gateway/office.compose.yaml), export `OFFICE_IMAGE_SHA256` (manifest, not config ID) and `OFFICE_REVISION` (original package revision) from the approved selection. Both are exactly 64 lowercase hex digits without prefixes. In Bash:

```sh
office() { docker compose -p apartment-office -f office.compose.yaml "$@"; }
[[ ${OFFICE_IMAGE_SHA256:-} =~ ^[0-9a-f]{64}$ && ${OFFICE_REVISION:-} =~ ^[0-9a-f]{64}$ ]] &&
  office config -q &&
  office up -d --pull never --no-build --wait --wait-timeout 60 office
```

Confirm `office ps` shows one healthy service and the listener is IPv4 loopback only. On failure stop it with `office down` and investigate before retrying. Health checks the local server, not HA, light state or permissions. [Restart unless stopped](https://docs.docker.com/reference/compose-file/services/#restart) applies on process exit, not unhealthy status alone. Startup, health checks and pairing never send light commands.

### Open, pair and stop after approval

On a trusted Mac, finish onboarding `ego lite.app` in `/Applications` or `~/Applications`. Use a private profile without untrusted extensions, recording or proxying. Reserve port 47821. Open two interactive terminals in `apps/apartment-dashboard`. In both, set `OFFICE_HOST` to the same approved SSH alias or `user@hostname`. Require a verified host key, noninteractive public-key login and permission to run the pairing command in Docker. The launcher rejects extra forwards and proxies and [forwards only loopback over SSH](https://man.openbsd.org/ssh.1#L).

1. Run `scripts/open-office "${OFFICE_HOST:?}"` and leave it in the foreground. Use only the Ego tab it opens at `http://127.0.0.1:47821/`. If the tunnel fails or the tab doesn't open, stop. Never reuse an existing listener.
2. With clipboard history and sharing off, run `scripts/open-office --copy-code "${OFFICE_HOST:?}"` in the second terminal. In Ego, paste into **Pairing code** and choose **Pair** within five minutes. Immediately clear the clipboard with `pbcopy </dev/null`. Never paste the code into a command, URL or chat. Use one tab; the session lasts at most 12 hours. Pairing does not test lights.
3. Close the tab **before** Ctrl-C in the first terminal. If SSH drops, close the tab immediately. Ending the tunnel does not stop the Pi service or revoke a grant. On the Pi use `docker exec apartment-office /gateway status laptop`, then `docker exec apartment-office /gateway revoke laptop`. Recheck status for `clock=ok`, zero pending and active grants and the revocation record. Record only the outcome, never credentials.
4. To withdraw, revoke first, then `office down`. Confirm the container and both loopback listeners are gone. Retire the Office credential in HA. For rotation, plan before expiry, revoke browser access, stop, replace the private token securely and recreate the service after approval. Verify fresh readings without sending commands and revoke the superseded token. For suspected exposure revoke immediately. For rollback use only a previously approved Office image, package and policy, retain current revocations and pair again; if none exists, stay stopped.

### Accept Office

Only the operator tests physical lights. Confirm the intended devices and fresh readings, then check individual power, supported adjustments and room results against the lights. Reject unexpected targets, incorrect partial results or replayed commands after reconnection. Restore the intended light settings before signing off.

## Other workflows

The remaining sections cover layout authoring, legacy viewers, development and prototypes. None installs Office or all-room controls. See the [operator runbook](../../docs/runbooks/home-display.md) for backups, the separate Mac monitor and frame recovery.

## Edit a private display

Use the Mac editor, not the paired viewer or the simulated preview's export. From this directory use Python 3.13 in `.venv`, Bun, Node with the locked Playwright dependency and installed Brave Origin. Keep one writer. Set `inputs` to an absolute, writable **copy** of the approved inputs outside Git on encrypted storage, and `pkg` to a new sibling path. Use directories `0700`, files `0600`, no symlinks.

The inputs are `source.json`, `plan.svg` and `preferences.json`. Require a version 1 `live` source with the reviewed drawing hash, unambiguous pins and verified HA registry bindings for lights only. See the [fictional source example](tests/test_gateway_revision.py) and [package validator](scripts/display_package.py). Never infer identities from names. For a new source **only if preferences are missing**, run `.venv/bin/python -B -m scripts.display_package init "$inputs/source.json" "$inputs/preferences.json"`.

```sh
umask 077
CHROMIUM_EXECUTABLE='/Applications/Brave Origin.app/Contents/MacOS/Brave Origin' \
  node scripts/display-author.mjs "${inputs:?}"
```

Select a room or fixture. Edit its label, icon or order. Tap to position a pin, use arrows to adjust or **Unplace** to keep the light in the list only. **Preview** before **Save**. The [offline editor](scripts/display-author.mjs) updates only `preferences.json` on the Mac, not HA or the running display. If inputs changed, close and reopen to reconcile. Reopen after saving to check the result.

```sh
.venv/bin/python -B -m scripts.display_package build \
  "$inputs/source.json" "$inputs/plan.svg" "$inputs/preferences.json" "${pkg:?}" &&
  .venv/bin/python -B -m scripts.display_package status "$pkg"
```

Require `live`, expected counts, zero ambiguous and unverified entries, and only intentional unplaced lights. Back up the editable inputs and immutable package separately. Use the returned `revision` for [host provisioning and gateway selection](../../docs/runbooks/home-display.md#select-and-apply-each-stage). A layout-only update uses the approved image with the new private revision; never edit a published directory. Pair each browser again after switching.

## Try the lighting controls offline

Build a single file with fictional rooms and lights, then open it locally. No server or Home Assistant account is involved.

```sh
umask 077
review=$(mktemp -d)
.venv/bin/python -B -m scripts.display_offline --fictional --interactive "$review/index.html"
open "$review/index.html"
```

**Home** shows the whole apartment. Choose a room or use the list to find lights without map pins. Tap a pin or a light’s name to open its card. Choose **Details** for exact colour readings and **X** to close. To switch a light on or off, use its switch or hold its pin for at least half a second, then release. Room changes stay pending until the simulation responds. A partial result means only some lights changed. Tap **Back to screensaver** to return to the Daylight clock. Browser Back and Forward still work.

Choose **Light**, **Dark** or **Auto** under **Appearance**. Auto uses Light from 07:00 until 22:00 local time and Dark otherwise. This does not change screen brightness or sleep.

On **Home**, choose **Edit layout** beside **Simulated**. Select a room or fixture to rename or reorder it. Tap the plan to place a pin, use arrow keys to move it or choose **Unplace**. **Preview** the draft, then **Edit**, **Save** or **Cancel**. **Reset** and **Import** change only the draft. Import requires a matching version 1 preview file.

**Save** keeps preferences in this browser for this drawing and device list. It never edits source files. If storage is blocked, **Apply** lasts until reload. **Export** downloads `display-preferences.json`. Keep it private: it contains names, icons, order, pin changes, preview IDs and a drawing fingerprint, but no Home Assistant bindings.

**Frame** previews screen brightness, sleep and the device menu. Wake with one tap. The sliders icon simulates external changes and connection problems. Refresh resets the simulation. Nothing here changes a real light, screen or device setting.

To verify the interactive file with an installed Chromium browser, set `CHROMIUM_EXECUTABLE` to its executable path and run `node tests/review.mjs "$review/index.html"`. `node --test tests/simulation.mjs` and `.venv/bin/python -m unittest discover -s tests -p test_display_commands.py` exercise simulated feedback and the isolated server policy. Neither command adds a write route to the viewer.

## Read-only display rehearsal

With the local dependencies below installed, run `make display-preview` in this directory and open [the display](http://127.0.0.1:4174/). Choose a room, then a light. The readings change automatically. **Preview** means fictional data: no sign-in, device commands, Home Assistant connection or frame required. Stop with Ctrl-C. This is separate from the interactive design studio.

For an optional protocol check, `tests/ha-container` uses the locally cached `homeassistant/home-assistant:2026.12.2` image. It runs Home Assistant with temporary storage, invented lights, no external network and no published ports. It checks the subscription API, not sidebar embedding or the physical frame.

### Rehearse a release

Run these separately with local Docker, the cached image above and the project dependencies. No live account or frame is required.

| Command | What it checks |
|---|---|
| `node tests/editor.mjs` | Build a fictional interactive file and exercise layout editing with `CHROMIUM_EXECUTABLE` set. No Home Assistant required. |
| `node tests/author.mjs` | Exercise the Mac editor against fictional private inputs with `CHROMIUM_EXECUTABLE` set. |
| `node tests/gateway.mjs` | Temporary TLS, pairing, read-only updates, revocation and a generic sandboxed iframe on a second loopback origin. Requires OpenSSL. Does not open the Home Assistant sidebar. |
| `node tests/sidebar.mjs` | Open an authenticated Home Assistant Webpage from the sidebar in a networkless Python TLS lab. Exercise pairing, navigation, stale readings, recovery and revocation at laptop and phone sizes. Requires OpenSSL and `CHROMIUM_EXECUTABLE`. Fictional lights only, not a live installation. |
| `.venv/bin/python -B tests/persistence` | Native dashboard save, reviewed CLI edit, restart, local role tasks and encrypted restore. Uses the Ansible virtualenv, jq, age and fictional Homebridge files. No bridge starts. |
| `.venv/bin/python -m scripts.display_offline --fictional /tmp/display.html` | Build a new, standalone simulated page with Bun. No server. The [unsigned launcher](../../docs/runbooks/home-display.md#offline-launcher-trial) uses this page. |

Keep private inputs in an owner-only directory on encrypted storage outside Git. `.venv/bin/python -m scripts.display_package init SOURCE PREFERENCES` creates preferences once. Use `build SOURCE PLAN PREFERENCES NEW_DIRECTORY` instead of `init` for each revision. Preserve source, art and preferences separately in an encrypted backup. Never overwrite them to update the app. `status NEW_DIRECTORY` reports counts and the revision.

A preview package has simulated readings and cannot be used by the gateway. Use `.venv/bin/python -m scripts.display_offline --preview-package NEW_DIRECTORY NEW_FILE` for private offline review. Never serve, share or install that file.

For an interactive private review, add `--interactive --profiles PROFILES`. Use an owner-only JSON file with exactly one entry per light key, each with boolean `brightness`, `white` and `color` fields. These enable simulated controls only. Neither the file nor the preview grants permission to operate a real device.

### Rehearse one light in isolation

**This trial is not in viewer releases and does not authorize testing against your home.** From this directory, with the project dependencies, OpenSSL, Brave Origin, a local Docker socket and the cached HA image above, run:

```sh
CHROMIUM_EXECUTABLE='/Applications/Brave Origin.app/Contents/MacOS/Brave Origin' node tests/trial.mjs
```

The test uses loopback HTTPS and isolated HA with fictional lights. It opens the approved light’s card from the map, checks power changes against HA and restores the original state. Only explicit **On** and **Off** are available, never room controls.

`.venv/bin/python -EsB -m scripts.display_trial --help` describes the separate loopback-only trial. It requires Python 3.13, `websockets` 15.0.1, the full package revision digest, one approved light and separate private files for the read-only feed and command tokens. One newly paired viewer gets access for at most 300 seconds. Existing sessions gain no control.

### Rehearse LAN access

From the repository root, `make -C ansible lan-lab` checks fictional names, DNS caching during an outage, time, HTTPS access and certificate rollback. The one-client test runs DNS and HTTPS on the same isolated address, with no upstream resolver or real dashboard. The lab uses the Ansible virtualenv, local Unbound and `dig`, and the cached Docker images pinned in [the LAN tests](../../ansible/tests/lan/). It does not publish ports, change your resolver or issue public certificates.

Build the gateway locally with Rust 1.100.1, the `aarch64-unknown-linux-musl` target installed, `cargo-auditable` 0.7.8 and the locked crates cached. The LAN tests also use a cached Python Alpine image and the `websockets` 15.0.1 wheel for fixtures only. Neither ships in the gateway. From the repository root, run these in order:

The browser check requires installed Brave Origin and locked Playwright. Keep debug and protocol logging off. The revision check needs `age` on `PATH`.

```sh
(cd apps/apartment-dashboard/gateway && cargo auditable build --frozen --release --target aarch64-unknown-linux-musl)
BINARY="$PWD/apps/apartment-dashboard/gateway/target/aarch64-unknown-linux-musl/release/apartment-gateway"
ansible/.venv/bin/python -B ansible/tests/lan/viewer.py "$BINARY"
ansible/.venv/bin/python -B ansible/tests/lan/viewer.py "$BINARY" --home-assistant
ansible/.venv/bin/python -B ansible/tests/lan/viewer.py "$BINARY" --display-pilot --home-assistant
export CHROMIUM_EXECUTABLE='/Applications/Brave Origin.app/Contents/MacOS/Brave Origin'
COMPOSE_PROGRESS=quiet node apps/apartment-dashboard/tests/rust_browser.mjs "$BINARY"
COMPOSE_PROGRESS=quiet node apps/apartment-dashboard/tests/rust_browser.mjs "$BINARY" --sidebar
(cd apps/apartment-dashboard && .venv/bin/python -B -m tests.test_gateway_revision "$BINARY")
(cd apps/apartment-dashboard && .venv/bin/python -B -m tests.gateway_container "$BINARY")
```

`viewer.py` pairs an HTTPS/WSS client through Caddy to the [network-isolated gateway](gateway/compose.yaml). The default uses a fictional HA socket. `--home-assistant` runs the cached `homeassistant/home-assistant:2026.12.2` image with invented lights and a temporary Unix relay to HA on loopback. It checks allowed lights, unavailable versus disconnected readings and recovery after token replacement and a rename without pairing again. `--display-pilot` adds isolated DNS, a certificate for one name and denial from a second client.

`rust_browser.mjs` exercises the Rust viewer standalone; `--sidebar` uses a **synthetic** sandboxed HTTPS parent and a disallowed sibling, not the HA sidebar UI. The Python sidebar test uses a different server. `test_gateway_revision` checks private package revisions; `gateway_container` checks updates and rollback with a disposable viewer database. None proves a live installation or starts the [host relay](gateway/display-ha.socket).

The containers use a read-only clock marker from `systemd-timesyncd`. Set `TIMESYNC_UID` to its verified numeric owner on the target host, not a value copied from the lab. Missing or untrusted markers block startup.

### Release the LAN gateway

Use the [gateway release runbook](../../docs/runbooks/home-display.md#release-the-lan-gateway) for approval, publication and verification. The following local checks and read-only rollout exercises do not publish or deploy either control mode.

From this directory, `python3 -B -m unittest discover -s gateway/ci -p 'test_*.py'` checks release policy without registry access. For a local Trivy scan of an existing image archive, use `.venv/bin/python -B -m gateway.ci.scan ARCHIVE SBOM` with a current cached vulnerability database and the matching `gateway/Cargo.lock`. The SBOM must show the required Rust crates at their locked versions. This does not publish or attest a release.

With the same cached inputs as above, run these from the repository root:

```sh
ansible/.venv/bin/python -B ansible/tests/lan/gateway_plan.py
ansible/.venv/bin/python -B ansible/tests/lan/gateway_rollout.py "$BINARY"
```

The first runs Ansible against a disposable container, rejects stale approvals and recovers an interrupted upgrade without credentials. The second uses temporary Docker volumes and a fictional HA peer to check the Compose switch, an unhealthy candidate, a controller killed before promotion, offline recovery before any rollback version exists, rollback with the peer stopped and recovery of a stopped container. Neither exercises GHCR, real credentials, live host mounts or your network.

### Stage and roll back the direct TLS viewer

This is a separate Python rehearsal, **not a deployment fallback** for the Docker gateway. Run `.venv/bin/python -B -m unittest discover -s tests -p test_display_release.py` with OpenSSL for an isolated update and recovery exercise. It uses a disposable local service and TLS, not a Pi or a live Home Assistant.

Build code only with `.venv/bin/python -B -m scripts.display_release build 1.0.0 "$work/release-1"` in an owner-only directory outside the checkout. Keep the reviewed controller separate from the release being installed. See `--help` for the target directory layout and service prerequisites.

Boot setup is optional and separately approved. The [native service playbook](../../ansible/playbooks/display-native.yml) needs a dedicated unprivileged user with a working systemd user bus. Use the reviewed controller’s canonical path outside the service root. Keep the root, `target.json` and private inputs owner-only. Stop if an existing `home-display.service` differs or has drop-ins; do not overwrite it.

`provision` installs a disabled unit, not a release. After a separate deployment, `enable` requires the reviewed active release digest and existing user lingering. `disable` removes boot startup without stopping the viewer. The playbook never enables lingering. Rehearse offline with `.venv/bin/python -B -m unittest tests.test_display_native`.

On a separately approved and provisioned host, `deploy ROOT RELEASE` and `rollback ROOT BACKUP_DIGEST` print a plan. Only append `--approve PLAN_DIGEST` after reviewing the target and change. `rollback ROOT none` stops the service. Code rollback does not restore private state or undo edits. Maintain separate encrypted backups.

### Protected read-only viewer

**LAN gateway:** after [approved startup](../../docs/runbooks/home-display.md#enable-https-and-the-ha-webpage), open the display HTTPS root directly in each browser profile. Issue a different opaque `VIEWER` per profile on the host. Use 1–64 letters, digits, `_` or `-`, starting with a letter or digit. Set `LIFETIME` to 1–2592000 seconds (30 days maximum). Use the verified gateway container and a new `CODE_FILE` in a private directory. Never log the code or put it in a URL.

```sh
(umask 077; set -C; docker exec "${CONTAINER:?}" /gateway issue "${VIEWER:?}" "${LIFETIME:?}" > "${CODE_FILE:?}")
```

Enter the code once in **Pair this browser** within five minutes, then remove the code file. A replacement code cancels the pending one; redeeming it replaces the prior session. The host-only `__Host-display` cookie uses `Secure`, `HttpOnly`, `Path=/`, `SameSite=Strict` and a `Max-Age` matching the grant. Access ends at expiry or after 12 hours idle, even if the cookie remains. Check a grant with `docker exec "$CONTAINER" /gateway status "$VIEWER"` (omit the viewer for totals). `docker exec "$CONTAINER" /gateway revoke "$VIEWER"` invalidates the pending code and session.

**HA Webpage:** only the paired root page may be framed by the exact configured HTTPS parent. Without `gateway_ha_origin`, framing is denied. Pairing and WebSocket requests stay on the display origin. Use the same browser profile for HA; if cookies are blocked use the direct URL, not a weaker cookie policy. Pair again after a display origin, HA parent or private revision change, including rollback. HA login and viewer revocation are independent.

**Native Python direct TLS only:** `.venv/bin/python -m scripts.display_gateway --help` describes its separate inputs and optional `--parent`. It uses its own TLS key, certificate and SQLite state. Manage grants with `.venv/bin/python -m scripts.display_access DATABASE issue VIEWER --lifetime SECONDS`, `status` or `revoke VIEWER`. Do not import this database into the Rust gateway.

In the browser console, `displayHealth()` shows the client version, visible page, connection and seconds since the last snapshot. This is not proof that a physical screen is lit.

## Run on macOS

Use Python 3.13 via uv, Node 26 with npm, GNU Make and Google Chrome. To test with another installed Chromium browser, set `CHROMIUM_EXECUTABLE` to its executable path. From the repository root:

```sh
cd apps/apartment-dashboard
make build
make preview
```

Open [the frame preview](http://127.0.0.1:4173/frame) for the full landscape screen, [WebView](http://127.0.0.1:4173/frame?webview) for the space below the browser toolbar, or [the studio](http://127.0.0.1:4173/) for your current window. Try Read, Relax and Movie. Refresh to pick up edits in `preview/` and reset the simulated devices. Stop with Ctrl-C.

[Home display](http://127.0.0.1:4173/display) opens the illustrated overview. Select a room to control it on the floor plan. Tap the clock to return, or wait 90 seconds. The sliders icon on the overview opens the fictional scenarios. All readings, including the time, are simulated.

To freeze the mock, run `node scripts/display-reference.mjs capture design/<new-name>`. Run `node scripts/display-reference.mjs check design/<name>` with the same browser and system fonts to compare every pixel. Differences appear under `output/preview/diff-*.png`. References stay local; capture refuses to overwrite them.

[Compare concepts](http://127.0.0.1:4173/compare) switches between Atlas (map), Switchboard (controls) and Daylight (overview) with keys 1–3. All three share one fictional home in memory. **Demo** lets you disconnect the feed, deny camera access, empty lists or reset the household. No changes leave the page.

The first build installs locked dependencies locally and fetches two checksum-pinned [Hollako v2.12.4](https://github.com/Hollako/Home-Assistant-3D-Floorplan/releases/tag/v2.12.4) files. The preview serves only the required files on loopback. No CDN, account, Blender install or HA token is needed.

[Apartment mock](http://127.0.0.1:4173/frame?apartment) · [Responsive](http://127.0.0.1:4173/apartment). Tap a bulb to show that room’s controls, or tap the room itself to zoom. Drag to rotate. The four preset buttons in the side panel affect the selected room; **Scenes** affects all lights. Rooms, device placements, playback and light states are fictional. Refresh to reset. This view is separate from the studio and is not part of the Home Assistant YAML.

Use **More** (•••) for appearance. Tap the color circle next to brightness for color and white temperature. Tap outside or press Escape to dismiss without moving the device list. Reset appears after you move the camera.

[Read-only apartment](http://127.0.0.1:4173/apartment?monitor) shows synthetic readings without device commands or scenes. **Offline · last known** means the feed stopped; **Unavailable** applies to one device. Missing readings show as **Unknown**, not as off or zero. Run `node tests/monitor.mjs` to replay changes and reconnection in an isolated browser.

## Edit and verify

Use the [dashboard artwork guide](../../docs/reference/dashboard-artwork.md) when generating or changing an illustration. Keep editable furniture, light positions and lighting effects separate from the room drawing.

| Change | Source | Check |
| --- | --- | --- |
| Room, openings, furniture and anchors | `config/floorplan.json`, `config/materials.json` | `make model` |
| Mesh optimization and validation | `scripts/asset.mjs` | `make assets` |
| Entity actions, lighting presets and zone | `config/bindings.yaml`, `scripts/card.py` | `make dashboard` |
| Local controls and themes | `preview/` | `make test` |
| Read-only browser and feed | `display/`, `shared/`, `scripts/display_*.py` | `node tests/read-only.mjs` and `.venv/bin/python -m unittest discover -s tests -p 'test_display_*.py'` |

`make build` runs all stages, including Playwright in installed Chrome. Inspect `output/preview/` for screenshots and the dimensioned plan, `output/validation.json` for hashes and checks, and `output/khronos.json` for glTF diagnostics. Desktop results are not Frameo performance measurements.

`output/dashboard.yaml` pairs the same 3D card and preset actions with native Home Assistant light and temperature tiles. The browser simulates the devices and previews a custom layout, clock and color controls. It does not reproduce Home Assistant’s native styling or change any device.

Keep `config/` fictional. Keep private evidence under ignored `inputs/` (create `inputs/scans/` if needed). `schemas/` describes future measurements and approved entities. This build neither reads scans nor infers actual dimensions. Do not publish scans, exports, credentials, household screenshots or private geometry.

### Inspect a private scan separately

Place an unchanged USDZ under `inputs/scans/` on encrypted storage. Run `uv run --locked --group scan python scripts/scan.py inputs/scans/<file>.usdz`. Open the resulting SVG in `output/private/` locally. The drawing projects named structural meshes with their world transforms; it does not infer room boundaries, calibrate dimensions or place devices. The normal build and preview server never use it.

## Optional landscape frame check

With **only the intended frame** authorized over ADB (or selected with `ANDROID_SERIAL`), run `node tests/frame.mjs` after a successful build. This opens a temporary WebView Shell page in the foreground and orbits the synthetic room. The test sends the preview over ADB, not a LAN web server. No installation or login. The loaded page works until it is reloaded or the activity closes. Return with Home and turn off ADB after testing.

`output/validation.json` records the visible viewport, load time over the debugging transport and WebGL redraws during the gesture. Redraws are not display refresh rate or a sustained performance guarantee. A new build clears the device result.

## Home Assistant boundary

The synthetic **3D prototype** has no deploy step. Before a trial, review the bindings, resource URLs and diff, then take a [verified encrypted snapshot](../../docs/runbooks/home-display.md#encrypted-snapshots). **Approval required** for any upload, resource registration or dashboard change. `/local` assets do not require authentication; never use that route for private geometry.

For an approved synthetic trial only: on the HA Container host, stage `apartment.glb` and `three.bundle.min.js` in an otherwise unused `/config/www/` path matching the generated URLs. Register `Home-Assistant-3D-Floorplan.js` from the same release once as a module. Never replace existing files. Use a separate storage dashboard at `/apartment-pilot/studio`, not **Home**. Map only approved trial entities before saving the YAML through the raw editor. Reload the browser and confirm the assets load. To roll back, remove the trial dashboard and only its newly added, unshared resource and files.
