# Away access

You get the [HTTPS names](https-names.md) `home.mrugesh.net`, `homeassistant.home.mrugesh.net` and `homebridge.home.mrugesh.net` away from home, over Tailscale only.

**[Set up](#set-up)** · **[Check](#check)** · **[Repair](#repair)** · **[Undo](#undo)**

On a device with Tailscale on, [tailnet DNS](../reference/tailscale.md#dns) asks dnsmasq on the Pi for these names. dnsmasq answers with the Tailscale address of the Pi, and listens on Tailscale only. Traefik answers at that address. With Tailscale off, the names work at home only, as before. Apple Home does not use this path.

> [!CAUTION]
> The output of the plays, `dig`, `tailscale` and `tofu` on this page can show the Tailscale address or the tailnet name. Do not post it.

## Before you start

- [ ] 1Password is unlocked.
- [ ] Your checkout is on `main` and is up to date.
- [ ] The Mac is on the home network. The plays connect to `192.168.1.200`.
- [ ] The Mac is signed in to the tailnet of the Pi, with Tailscale on.
- [ ] The [HTTPS names](https-names.md#check) work.
- [ ] [Ansible setup](ansible-playbooks.md#set-up) is complete.
- [ ] You did the [checks of OpenTofu](opentofu.md#before-you-start) for `terraform/tailscale`.
- [ ] You have a verified [encrypted snapshot](../reference/home-assistant.md#encrypted-snapshots).
- [ ] The Tailscale app on the phone is version 1.88.1 or later.

## Set up

Do the steps in this order. No other device asks the Pi for the names before step 14. If a step from 4 to 10 fails, stop, and do steps 4 to 8 of [Undo](#undo).

### Store the address

1. Read the Tailscale address of the Pi.

   **Not run**

   ```bash
   tailscale ip -4 home
   ```

2. In 1Password, put that address in the field that [`op.refs`](../../terraform/tailscale/op.refs) names for `TF_VAR_home_dns_nameserver`. Do not put the address in a file of this repository.

### Deploy the Pi

3. From `ansible/`, do a dry run.

   **Not run**

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags tailscale,dnsmasq --check --diff
   ```

   **You see:** `failed=0`. The changes are the packages, the folder, the config file and the service of dnsmasq only.

> [!WARNING]
> Homebridge restarts itself at 00:13, 04:13, 08:13, 12:13, 16:13 and 20:13 IST. Do the deploy and the reboot at least 10 minutes away from these times.

4. Deploy. After this step, the Pi does not use tailnet DNS. This changes [the DNS of an exit node on the Pi](../reference/tailscale.md#dns).

   **Not run**

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags tailscale,dnsmasq
   ```

   **You see:** `failed=0`.

### Reboot the Pi

5. Do a dry run of the reboot. It reboots nothing. The reboot is necessary because a container keeps the old DNS server until it starts again.

   **Not run**

   ```bash
   ansible-playbook playbooks/maintenance/reboot.yml -l home --check --diff
   ```

> [!WARNING]
> The next command restarts Homebridge. Apple Home loses its accessories until Homebridge is up.

6. Reboot the Pi.

   **Not run**

   ```bash
   ansible-playbook playbooks/maintenance/reboot.yml -l home
   ```

7. Run the deploy again. The checks of the role now run after the reboot.

   **Not run**

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags tailscale,dnsmasq
   ```

   **You see:** `changed=0` and `failed=0`.

8. Ask dnsmasq for a name over Tailscale.

   **Not run**

   ```bash
   dig +short @"$(tailscale ip -4 home)" homeassistant.home.mrugesh.net
   ```

   **You see:** the address from step 1.

9. Ask the home address of the Pi. It must give no answer.

   **Not run**

   ```bash
   dig +time=2 +tries=1 @192.168.1.200 home.mrugesh.net
   ```

   **You see:** exit code 9.

10. In Apple Home, switch one Office light.

### Apply the DNS rule

11. From `terraform/tailscale` on `main`, [load the stack](opentofu.md#before-you-start), then load the new field.

    **Not run**

    ```bash
    direnv reload
    ```

12. Initialize the stack.

    **Not run**

    ```bash
    tofu init
    ```

13. Read the plan.

    **Not run**

    ```bash
    tofu plan
    ```

    **You see:** one added split DNS entry for `home.mrugesh.net`, with "use with exit node" on, and no other change.\
    **If not:** stop.

14. Apply. Approve only the same plan.

    **Not run**

    ```bash
    tofu apply
    ```

### Test on the phone

15. Open the three names in each row of this table. After a change of network, wait one minute before you count a row as failed.

    | Phone | Tailscale | Exit node | You see |
    | --- | --- | --- | --- |
    | Mobile data, Wi-Fi off | On | None | All three names open, with no certificate warning |
    | Mobile data, Wi-Fi off | On | An exit node on Linux, then another exit node | The same |
    | Mobile data, Wi-Fi off | Off | None | All three names fail |
    | At home, on Wi-Fi | On, then off | None | All three names open, and one Office light switches from Apple Home |

## Check

1. On the Mac, with Tailscale on, read the Tailscale address of the Pi.

   **Not run**

   ```bash
   tailscale ip -4 home
   ```

2. Look up a name.

   **Not run**

   ```bash
   dscacheutil -q host -a name homeassistant.home.mrugesh.net
   ```

   **You see:** `ip_address:` with the address from step 1.

3. Open a page.

   **Not run**

   ```bash
   curl -sS -o /dev/null -w '%{http_code}\n' https://homeassistant.home.mrugesh.net/
   ```

   **You see:** `200`.

4. Do the test on the phone in step 15 of [Set up](#set-up).

## Repair

| You see | Do this |
| --- | --- |
| The names do not resolve with Tailscale on | See [DNS on the Pi](#dns-on-the-pi). To get in at once, turn Tailscale off at home, or use the [direct ports](https-names.md#direct-ports). |
| The names fail only with an exit node | Run the [plan check](#dns-rule). Check the version of the Tailscale app. |
| Connection refused | The proxy is down. See [Proxy down](https-names.md#proxy-down). |
| A page opens at home but not away | Check that Tailscale is on. A phone that just left home can hold the home address: wait one minute. Then run the [plan check](#dns-rule), and check the [access rules](../reference/tailscale.md#access-rules). |
| A device cannot log in, or gets `403` | See [Blocked device](https-names.md#blocked-device). |
| `ssh` by name fails | At home, use `ssh "<SSH user>@192.168.1.200"`. Replace `<SSH user>` with the SSH user of the Pi. |
| The Pi joined the tailnet again | It has a new address. See [New address](#new-address). |
| On a Mac, the names work at home only | Sign the Mac in to the tailnet of the Pi. |

### DNS on the Pi

A device that the [access rules](../reference/tailscale.md#access-rules) keep away from the Pi cannot resolve the names while its Tailscale is on, also at home. For each other device, do these steps at home.

1. Check the service. Replace `<SSH user>`.

   **Not run**

   ```bash
   ssh "<SSH user>@192.168.1.200" 'systemctl is-active dnsmasq'
   ```

   **You see:** `active`.

2. From `ansible/`, do a dry run.

   **Not run**

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags dnsmasq --check --diff
   ```

3. Deploy. The checks of the role show the fault.

   **Not run**

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags dnsmasq
   ```

   **You see:** `failed=0`.\
   **If not:** stop dnsmasq with step 4 of [Undo](#undo), and remove any other file from `/etc/dnsmasq.d`. Then do this step again.

### DNS rule

1. From `terraform/tailscale` on `main`, [load the stack](opentofu.md#before-you-start), then compare it with the live state. This command changes nothing.

   **Not run**

   ```bash
   tofu plan -detailed-exitcode
   ```

   **You see:** exit code 0.\
   **If not:** for exit code 2, read the plan, then [apply the stack](opentofu.md#plan-and-apply-a-stack).

### New address

1. From `ansible/`, do a dry run.

   **Not run**

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags dnsmasq --check --diff
   ```

2. Deploy.

   **Not run**

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags dnsmasq
   ```

3. Do steps 1 and 2 of [Set up](#set-up), to change the 1Password field.
4. From `terraform/tailscale` on `main`, [load the stack](opentofu.md#before-you-start), then load the new value.

   **Not run**

   ```bash
   direnv reload
   ```

5. Read the plan.

   **Not run**

   ```bash
   tofu plan
   ```

   **You see:** a change of the nameserver for `home.mrugesh.net` only.

6. Apply. Approve only the same plan.

   **Not run**

   ```bash
   tofu apply
   ```

## Undo

> [!CAUTION]
> The names stop to work away from home.

Steps 1 to 3 put each device back on the home path.

1. Remove the `split_dns` block for `home.mrugesh.net` from [`dns.tf`](../../terraform/tailscale/dns.tf), and [merge the change to `main`](../reference/changes.md#rules).
2. From `terraform/tailscale` on `main`, [load the stack](opentofu.md#before-you-start), then read the plan.

   **Not run**

   ```bash
   tofu plan
   ```

   **You see:** the removal of the split DNS entry for `home.mrugesh.net` only. If you never applied the entry, you see no change.

3. Apply. Approve only the same plan.

   **Not run**

   ```bash
   tofu apply
   ```

Do the next steps only if the Pi must also go back. A later services play that includes the `dnsmasq` role starts dnsmasq again.

4. Stop dnsmasq. Replace `<SSH user>`.

   **Not run**

   ```bash
   ssh "<SSH user>@192.168.1.200" 'sudo systemctl disable --now dnsmasq'
   ```

5. Set `tailscale_accept_dns: true` in [`home.yml`](../../ansible/inventories/arpigesh/host_vars/home.yml), and [merge the change to `main`](../reference/changes.md#rules).
6. From `ansible/`, do a dry run.

   **Not run**

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags tailscale --check --diff
   ```

7. Deploy.

   **Not run**

   ```bash
   ansible-playbook playbooks/services.yml -l home --tags tailscale
   ```

8. A container keeps the old DNS server until it starts again. To change that at once, do steps 5 and 6 of [Set up](#set-up), with the warnings above them.
