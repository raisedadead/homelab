# Mac Work Tailnet

Use a work tailnet while the Mac’s Tailscale app stays on the personal tailnet.

## Parts

- The Tailscale app: select the work account only when the whole Mac must be on that tailnet.
- An isolated Alpine guest in OrbStack: Tailscale starts with the guest and signs in to the work tailnet.
- The SSH rule: a `Match` block in `~/.ssh/config_private`, managed by chezmoi. It sends matching hosts through the guest when the app is not on the work tailnet.

## Use

Set `WORK_GUEST` (OrbStack name), `WORK_DEVICE` (Tailscale hostname), `WORK_HOST` (SSH target) and `WORK_CONTEXT` (SSH-based Docker context) from your private configuration.

- SSH: run `ssh "${WORK_HOST:?}"`.
- Docker: run `docker --context "${WORK_CONTEXT:?}" ps`. The context uses the same SSH rule.
- Tailnet status: run `orb -m "${WORK_GUEST:?}" -u root tailscale status`.
- Stop: run `orb stop "${WORK_GUEST:?}"`.

If the guest is stopped, the first `ssh` starts it. If the status command shows `failed to connect to local tailscaled`, wait 10 seconds and run it again.

## Limits

Direct `kubectl` connections and tailnet service URLs do not use the SSH rule. Switch the Mac to the work tailnet for those.

## Switch the Mac

1. In the Tailscale menu, select the work account.
1. Do the work.
1. In the Tailscale menu, select the personal account.

While the app is on the work tailnet, the Mac is not on the personal tailnet. SSH then connects directly without the guest.

## Log In Again

If `ssh` waits 60 seconds and shows `Connection closed by UNKNOWN port 65535`, run `orb -m "${WORK_GUEST:?}" -u root tailscale status --json | jq -r .BackendState`:

- `NeedsLogin`: the login expired. Do the steps below.
- `Running`: the tailnet does not know that host. Check the host name.

To log in again, do these steps:

1. Run `orb -m "${WORK_GUEST:?}" -u root tailscale up --force-reauth --hostname="${WORK_DEVICE:?}" --accept-dns=true`.
1. Open the URL that the command shows.
1. Sign in with the work tailnet account.
1. Run `orb -m "${WORK_GUEST:?}" -u root tailscale status --json | jq -r '.User[(.Self.UserID|tostring)].LoginName'`. Make sure that it shows that account.

If it shows a different account, remove the guest device in the admin console and do the steps again.

## How the Rule Works

Replace the angle-bracket fields in this SSH configuration template with the values from your private configuration:

```
Match host "<work-host-pattern>" !exec "/usr/local/bin/tailscale status --json 2>/dev/null | /opt/homebrew/bin/jq -e '.BackendState == \"Running\" and .CurrentTailnet.Name == \"<work-tailnet-name>\"' >/dev/null"
  HostName %h.<work-dns-suffix>
  ProxyCommand ssh <guest>@orb 'i=0; until tailscale ip -4 %h >/dev/null 2>&1; do i=$((i+1)); [ $i -ge 60 ] && exit 1; sleep 1; done; exec tailscale nc %h %p'
```

- The `exec` test is true when the app runs on the work tailnet. Then the rule does not apply.
- OrbStack starts the guest if it is stopped.
- The loop waits until Tailscale in the guest knows the host, for 60 seconds at most.
- `tailscale nc` connects through Tailscale, so the guest DNS is not necessary.

Do not use `ProxyJump <guest>@orb`. OrbStack resolves the host name before the guest network starts, so the first connection fails.

The SSH keys stay in the 1Password agent on the Mac. The guest only carries the TCP connection.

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
1. Run `ssh "${WORK_HOST:?}" true`. The command exits with 0.
