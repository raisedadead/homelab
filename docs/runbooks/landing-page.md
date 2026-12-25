# Landing page

You get one page at `https://home.mrugesh.net` with a link to each service, on the home network. To open it away from home, see [Away access](away-access.md).

**[Set up](#set-up)** · **[Change a link](#change-a-link)** · **[Check](#check)** · **[Repair](#repair)** · **[Undo](#undo)**

The page is only a door to the services. It has no status, no data and no controls for them. Do not add any.

A Caddy container named `landing` serves the page from `/opt/landing` on the Pi. It uses host networking and listens on `127.0.0.1:8080`. Traefik sends the bare name `home.mrugesh.net` to it. Anyone on the home network can open the page, with no login. After the setup of [away access](away-access.md), a tailnet device that the [access rules](../reference/tailscale.md#access-rules) let reach the Pi can also open it.

The page and its two icons are files in the [`landing` role](../../ansible/roles/services/landing/). The icons `home-assistant.svg` and `homebridge.svg` come from [homarr-labs/dashboard-icons](https://github.com/homarr-labs/dashboard-icons/tree/a3b1928ca23eb004d33577c7473474aeb0d58bef) at commit `a3b1928ca23eb004d33577c7473474aeb0d58bef`, under Apache-2.0.

## Before you start

- [ ] The [conditions for HTTPS names](https-names.md#before-you-start) are true.
- [ ] Docker is installed on the Pi.

## Set up

Run the commands from `ansible/`, on `main`.

1. Do a dry run, and read each change.

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags landing,traefik --check --diff
   ```

   **You see:** `failed=0` in the play recap.

> [!WARNING]
> The next step restarts Traefik if its routes change. The HTTPS names stop for some seconds.

2. Deploy.

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags landing,traefik
   ```

   **You see:** `failed=0`.\
   **If not:** go to [Repair](#repair).

## Change a link

Each link is one `<li>` in [`index.html`](../../ansible/roles/services/landing/files/index.html). The page has a style for two links only. A third link needs its own `li:nth-child(3)` style. A new icon file also needs an entry in [the tasks of the role](../../ansible/roles/services/landing/tasks/main.yml).

1. Edit the `<li>` of the link.
2. [Merge the change to `main`](../reference/changes.md#rules).
3. From `ansible/`, do a dry run.

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags landing --check --diff
   ```

4. Deploy. This does not restart Traefik.

   **Not run**

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags landing
   ```

   **You see:** `failed=0`.

## Check

1. Open the page.

   ```bash
   curl -sS -o /dev/null -w '%{http_code}\n' https://home.mrugesh.net/
   ```

   **You see:** `200`.

2. Open the Home Assistant icon.

   ```bash
   curl -sS -o /dev/null -w '%{http_code}\n' https://home.mrugesh.net/home-assistant.svg
   ```

   **You see:** `200`.

3. Open the Homebridge icon.

   ```bash
   curl -sS -o /dev/null -w '%{http_code}\n' https://home.mrugesh.net/homebridge.svg
   ```

   **You see:** `200`.

4. Check the redirect from HTTP.

   ```bash
   curl -sS -o /dev/null -w '%{http_code}\n' http://home.mrugesh.net/
   ```

   **You see:** `301`.

5. Read the log of the container.

   ```bash
   ssh "<SSH user>@home.mrugesh.net" 'docker logs --tail 20 landing'
   ```

   **You see:** at each start, one error about `storage_clean`. It is harmless, because the disk of the container is read-only.

## Repair

The services still open by [their own names](https-names.md) when the page does not.

| You see | Do this |
| --- | --- |
| `404` | The route is missing in `traefik_routes`, in [`home.yml`](../../ansible/inventories/arpigesh/host_vars/home.yml). Add it on `main`, then run [Set up](#set-up). |
| `502` | The page container is down. [Start it](#start-the-container). |

For other faults of the name or the certificate, see [HTTPS names](https-names.md#repair).

### Start the container

**Not run**

```bash
ssh "<SSH user>@home.mrugesh.net" 'docker start landing'
```

## Undo

The page holds no data, so you lose nothing. These steps do not change Homebridge or Home Assistant.

1. Revert the commit that added the page.

   **Not run**

   ```bash
   git revert c4d48bc
   ```

2. [Merge the revert to `main`](../reference/changes.md#rules).
3. From `ansible/`, do a dry run.

   **Not run**

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags traefik --check --diff
   ```

> [!WARNING]
> The next step restarts Traefik. The HTTPS names stop for some seconds.

4. Remove the route.

   **Not run**

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags traefik
   ```

5. Stop and remove the container.

   **Not run**

   ```bash
   ssh "<SSH user>@home.mrugesh.net" 'docker compose -f /opt/landing/docker-compose.yml down'
   ```

6. Remove its files.

   **Not run**

   ```bash
   ssh -t "<SSH user>@home.mrugesh.net" 'sudo rm -rf /opt/landing'
   ```
