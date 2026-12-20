# Mac Work Tailnet

Use a work tailnet while the Mac’s Tailscale app stays on the personal tailnet.

## Parts

The Mac app stays on the personal tailnet. An isolated Alpine guest in OrbStack runs Tailscale on the work tailnet. The chezmoi-managed `Match` rule in `~/.ssh/config_private` sends matching SSH connections through the guest unless the Mac app is already on the work tailnet.

## Use

Set `WORK_GUEST` (OrbStack name), `WORK_DEVICE` (Tailscale hostname), `WORK_HOST` (SSH target) and `WORK_CONTEXT` (SSH-based Docker context) from your private configuration.

- SSH: run `ssh "${WORK_HOST:?}"`.
- Docker: run `docker --context "${WORK_CONTEXT:?}" ps`. The context uses the same SSH rule.
- Tailnet status: run `orb -m "${WORK_GUEST:?}" -u root tailscale status`.
- Stop: run `orb stop "${WORK_GUEST:?}"`.

The first matching SSH connection can start a stopped guest. If the status command cannot connect to `tailscaled`, wait briefly for startup and retry.

## Limits

Direct `kubectl` connections and tailnet service URLs do not use the SSH rule. Switch the Mac to the work tailnet for those.

## Switch the Mac

1. In the Tailscale menu, select the work account.
1. Do the work.
1. In the Tailscale menu, select the personal account.

While the app is on the work tailnet, the Mac is not on the personal tailnet. SSH then connects directly without the guest.

## Log In Again

If SSH closes after about a minute, the proxy may have timed out looking up the target. Check the guest before signing in again:

```sh
orb -m "${WORK_GUEST:?}" -u root tailscale status --json | jq -r .BackendState
```

- `NeedsLogin`: sign in again below.
- `Running`: check the guest's tailnet, target name, device and SSH service. Running does not mean the target is reachable.

1. Run `orb -m "${WORK_GUEST:?}" -u root tailscale up --force-reauth --hostname="${WORK_DEVICE:?}" --accept-dns=true`.
2. Open the URL it prints and sign in with the work account.
3. Check the login and tailnet in the guest:

   ```sh
   orb -m "${WORK_GUEST:?}" -u root tailscale status --json |
     jq -r '.User[(.Self.UserID|tostring)].LoginName, .CurrentTailnet.Name'
   ```

If you enrolled in the wrong tailnet, stop and remove only that guest's mistaken enrollment in its admin console before trying again.

## How the Rule Works

Replace the angle-bracket fields in this SSH configuration template with the values from your private configuration:

```
Match host "<work-host-pattern>" !exec "/usr/local/bin/tailscale status --json 2>/dev/null | /opt/homebrew/bin/jq -e '.BackendState == \"Running\" and .CurrentTailnet.Name == \"<work-tailnet-name>\"' >/dev/null"
  HostName %h.<work-dns-suffix>
  ProxyCommand ssh <guest>@orb 'i=0; until tailscale ip -4 %h >/dev/null 2>&1; do i=$((i+1)); [ $i -ge 60 ] && exit 1; sleep 1; done; exec tailscale nc %h %p'
```

The rule waits about a minute for the guest's Tailscale IPv4 lookup, then `tailscale nc` uses Tailscale peer lookup, not the guest's DNS resolver. A lookup alone does not prove the SSH port is reachable. Do not substitute `ProxyJump <guest>@orb`: name lookup can fail before a cold guest's network starts.

The guest carries only TCP; the SSH keys stay in the Mac's 1Password agent.

## Rebuild

Do these steps once, on a new Mac or after you delete the guest.

1. Run `orb create --isolated alpine:3.23 "${WORK_GUEST:?}"`.
1. Install Tailscale from the Alpine edge repository:

   ```
   orb -m "${WORK_GUEST:?}" -u root apk add \
     --repository=https://dl-cdn.alpinelinux.org/alpine/edge/community \
     tailscale tailscale-openrc
   ```

1. Run `orb -m "${WORK_GUEST:?}" -u root rc-update add tailscale default`.
1. Run `orb restart "${WORK_GUEST:?}"`.
1. Do the steps in [Log In Again](#log-in-again).
1. Run `chezmoi apply ~/.ssh/config_private`.
1. Keep the Mac app on the personal tailnet and run `ssh "${WORK_HOST:?}" true`. Expect exit 0; testing while the Mac is on the work tailnet does not check the guest path.
