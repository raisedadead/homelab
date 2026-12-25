# HTTPS names

You get Home Assistant at `https://homeassistant.home.mrugesh.net`, Homebridge at `https://homebridge.home.mrugesh.net` and the [landing page](landing-page.md) at the bare name `home.mrugesh.net`, on the home network. To use the names away from home, see [Away access](away-access.md).

**[Set up](#set-up)** · **[Add a service](#add-a-service)** · **[Check](#check)** · **[Repair](#repair)** · **[Replace the key](#replace-the-key)** · **[Replace the certificate](#replace-the-certificate)** · **[Undo](#undo)**

Traefik runs on the Pi with host networking, and its files are in `/opt/traefik`. It holds one Let's Encrypt certificate for `home.mrugesh.net` and `*.home.mrugesh.net`, and renews it without help. It does not check the certificate of Homebridge, which Homebridge signs itself. Only a hostile program on the Pi can use that gap.

## Before you start

- [ ] You are on the home network. The plays connect to `192.168.1.200`.
- [ ] `ssh "<SSH user>@home.mrugesh.net"` connects to the Pi. Replace `<SSH user>` with the SSH user of the Pi.
- [ ] Your checkout is on `main` and is up to date.
- [ ] [Ansible setup](ansible-playbooks.md#set-up) is complete, and 1Password is unlocked.
- [ ] The DNS records `home.mrugesh.net` and `*.home.mrugesh.net` are [applied](opentofu.md).
- [ ] The `bootstrap` stack made the [DNS token of the proxy](../reference/secrets.md#proxy-dns-token).
- [ ] If Home Assistant runs, its [proxy settings](../sites/arpigesh.md#home-assistant-proxy-settings) are confirmed. Without them, the play fails.

After the setup of [away access](away-access.md), a Mac with Tailscale on gets the Tailscale address of the Pi for these names. The checks on this page then test the path over Tailscale. An `ssh` command with the name then uses Tailscale SSH, which needs [two access rules](../reference/tailscale.md#access-rules). If it fails, use `192.168.1.200`.

## Set up

Use these steps for the first deploy. Run the commands from `ansible/`.

1. Do a dry run, and read each change.

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags traefik --check --diff
   ```

   **You see:** `failed=0` in the play recap.

2. Deploy with a test certificate. Browsers warn about this certificate until the next step.

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags traefik -e traefik_acme_ca=staging
   ```

   **You see:** `failed=0`.\
   **If not:** go to [Repair](#repair).

3. Deploy with the trusted certificate.

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags traefik
   ```

   **You see:** `failed=0`. The play checks the certificate, each service that runs, an unknown name and the redirect.\
   **If not:** go to [Repair](#repair).

4. In Home Assistant, under **Settings > System > Network > Home Assistant URL**, set **Local network** to `https://homeassistant.home.mrugesh.net`.

## Add a service

The wildcard record and certificate cover the new name. You add no DNS record.

1. Add one entry to `traefik_routes` in [`home.yml`](../../ansible/inventories/arpigesh/host_vars/home.yml). Replace `<name>` and `<port>`. The app must answer on the loopback address of the Pi.

   ```yaml
     - name: <name>
       url: http://127.0.0.1:<port>
   ```

   The name is `<name>.home.mrugesh.net`. To use a different name, add the optional `host` field with the full name.

2. [Merge the change to `main`](../reference/changes.md#rules).
3. From `ansible/`, do a dry run.

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags traefik --check --diff
   ```

4. Deploy. The play fails if a running app does not give `200` at `/`.

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags traefik
   ```

5. Open the new name. Replace `<name>`. The play skips a service that does not run.

   **Not run**

   ```bash
   curl -sS -o /dev/null -w '%{http_code}\n' "https://<name>.home.mrugesh.net/"
   ```

   **You see:** `200`, or a redirect such as `302`.

For an app that serves HTTPS with its own certificate, use an `https://` URL and add `skip_tls_verify: true`.

## Check

1. Open Home Assistant by name.

   ```bash
   curl -sS -o /dev/null -w '%{http_code}\n' https://homeassistant.home.mrugesh.net/
   ```

   **You see:** `200`.

2. Open Homebridge by name.

   ```bash
   curl -sS -o /dev/null -w '%{http_code}\n' https://homebridge.home.mrugesh.net/
   ```

   **You see:** `200`.

3. Check the redirect from HTTP.

   ```bash
   curl -sS -o /dev/null -w '%{http_code}\n' http://homeassistant.home.mrugesh.net/
   ```

   **You see:** `301`.

4. Check that an unknown name is refused.

   ```bash
   curl -sS -o /dev/null -w '%{http_code}\n' https://unknown.home.mrugesh.net/
   ```

   **You see:** `404`.

5. Read the certificate.

   ```bash
   openssl s_client -connect homeassistant.home.mrugesh.net:443 -servername homeassistant.home.mrugesh.net </dev/null 2>/dev/null | openssl x509 -noout -issuer -enddate -ext subjectAltName
   ```

   **You see:** an issuer with `Let's Encrypt` and without `STAGING`, a future end date and both names.

## Repair

| You see | Do this |
| --- | --- |
| Certificate missing: `TRAEFIK DEFAULT CERT`, or `No production certificate after 5 minutes` | [Read the proxy log](#proxy-log). Check that the Pi has internet. For a refused token, [replace the key](#replace-the-key). |
| `400` from Home Assistant | Set its [proxy settings](../sites/arpigesh.md#home-assistant-proxy-settings), and confirm them. |
| `404` | Check the spelling of the name. Check that `traefik_routes` has it, then deploy it as in [Add a service](#add-a-service). |
| `502` | The app does not answer. See [App down](#app-down). |
| Certificate warning | [Read the certificate](#check). If the issuer has `STAGING`, run step 3 of [Set up](#set-up). If the name has two labels before `home`, use one label. |
| `403`, or a device cannot log in to Home Assistant | See [Blocked device](#blocked-device). |
| No internet, and the names do not resolve | Use the [direct ports](#direct-ports). |
| The names do not resolve with Tailscale on | See [Away access repair](away-access.md#repair). |
| Connection refused on both names | See [Proxy down](#proxy-down). |

### Direct ports

These ports work at home without the proxy and without DNS:

| App | Address |
| --- | --- |
| Home Assistant | `http://192.168.1.200:8123` |
| Homebridge | `https://192.168.1.200:8581` (the browser warns about its own certificate) |

If the names do not resolve, use `ssh "<SSH user>@192.168.1.200"` in the commands on this page.

### Proxy log

```bash
ssh "<SSH user>@home.mrugesh.net" 'docker logs --tail 20 traefik'
```

### Proxy down

1. Check the container.

   **Not run**

   ```bash
   ssh "<SSH user>@home.mrugesh.net" 'docker ps -a --filter name=traefik'
   ```

2. Start it.

   ```bash
   ssh "<SSH user>@home.mrugesh.net" 'docker start traefik'
   ```

3. If it stops again, [read the log](#proxy-log), then run step 3 of [Set up](#set-up).

### App down

1. Find the app that is stopped or unhealthy.

   **Not run**

   ```bash
   ssh "<SSH user>@home.mrugesh.net" 'docker ps -a'
   ```

2. For Home Assistant, restart it.

   **Not run**

   ```bash
   ssh "<SSH user>@home.mrugesh.net" 'docker restart homeassistant'
   ```

> [!WARNING]
> The next command restarts Homebridge. Apple Home loses its accessories until Homebridge is up.

**Not run**

```bash
ssh "<SSH user>@home.mrugesh.net" 'docker restart homebridge'
```

### Blocked device

Home Assistant blocks an address after 5 wrong passwords. The block does not expire. See the [HTTP integration](https://www.home-assistant.io/integrations/http/).

1. Read the blocked addresses. The file appears at the first block.

   **Not run**

   ```bash
   ssh "<SSH user>@home.mrugesh.net" 'sudo cat ~/homeassistant/ip_bans.yaml'
   ```

2. Open the file. Remove the entry of the device. Save the file.

   **Not run**

   ```bash
   ssh -t "<SSH user>@home.mrugesh.net" 'sudo nano ~/homeassistant/ip_bans.yaml'
   ```

3. Restart Home Assistant.

   **Not run**

   ```bash
   ssh "<SSH user>@home.mrugesh.net" 'docker restart homeassistant'
   ```

## Replace the key

Use these steps when the DNS token of the proxy leaks or stops to work.

> [!CAUTION]
> The apply deletes the old token. You cannot get it back.

1. From `terraform/bootstrap` on `main`, [load the stack](opentofu.md#before-you-start), then read the plan.

   **Not run**

   ```bash
   tofu plan -replace=cloudflare_account_token.acme_dns
   ```

   Go on only if the plan replaces this token and updates its 1Password item, with no other change.

2. Replace the token. Approve only the same plan.

   **Not run**

   ```bash
   tofu apply -replace=cloudflare_account_token.acme_dns
   ```

3. From `ansible/`, do a dry run.

   **Not run**

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags traefik --check --diff
   ```

4. Copy the new token to the Pi. The play restarts the proxy.

   **Not run**

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags traefik
   ```

The play passes with the old certificate, so it does not test the new token. The next renewal does. To test it now, [replace the certificate](#replace-the-certificate).

## Replace the certificate

Use these steps when the private key of the certificate leaks, or to test the DNS token.

> [!WARNING]
> Let's Encrypt gives 5 certificates for the same names in 7 days ([rate limits](https://letsencrypt.org/docs/rate-limits/)). The names do not work with trust until the new certificate arrives.

1. Stop the proxy.

   ```bash
   ssh "<SSH user>@home.mrugesh.net" 'docker stop traefik'
   ```

2. Move the certificate store aside.

   **Not run**

   ```bash
   ssh "<SSH user>@home.mrugesh.net" 'sudo mv /opt/traefik/acme/acme-production.json /opt/traefik/acme/acme-production.json.old'
   ```

3. Start the proxy. It asks for a new certificate.

   ```bash
   ssh "<SSH user>@home.mrugesh.net" 'docker start traefik'
   ```

4. After some minutes, [check the certificate](#check). The end date must be later than before.
5. If the private key leaked, [revoke the old certificate](https://letsencrypt.org/docs/revoking/) before the next step. A new certificate does not stop the old one, which stays valid until its end date.
6. Remove the old store, which holds the old private key.

   **Not run**

   ```bash
   ssh "<SSH user>@home.mrugesh.net" 'sudo rm /opt/traefik/acme/acme-production.json.old'
   ```

If no certificate arrives, [read the log](#proxy-log).

To go back:

1. Stop the proxy.
2. Give the old file its first name.
3. Start the proxy.

## Undo

> [!CAUTION]
> The names stop to work on each device that uses them.

1. Stop the proxy. Homebridge and Home Assistant continue to run.

   ```bash
   ssh "<SSH user>@home.mrugesh.net" 'docker stop traefik'
   ```

2. Change each bookmark and app to the [direct ports](#direct-ports).
3. In Home Assistant, change the [local network URL](../sites/arpigesh.md#home-assistant-proxy-settings) to the direct address.

The proxy stays stopped after a reboot. A play with the `traefik` tag, `services` tag or no tag limit can start it again. To start it yourself, see [Proxy down](#proxy-down).
