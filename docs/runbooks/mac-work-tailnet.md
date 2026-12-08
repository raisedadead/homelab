# Mac Work Tailnet

This runbook tells how to use the freeCodeCamp tailnet from a Mac whose Tailscale app is on the personal tailnet.

## Parts

- The Tailscale app: it is on the personal tailnet. Select the freeCodeCamp account only when the whole Mac must be on that tailnet.
- `fcc-net`: an isolated Alpine machine in OrbStack. It runs Tailscale on the freeCodeCamp tailnet as `<device>`, logged in as the operator. Tailscale starts when the machine starts.
- The SSH rule: a `Match` block in `~/.ssh/config_private`, managed by chezmoi. It sends `*-vm-*` hosts through `fcc-net` when the app is not on the freeCodeCamp tailnet.

## Use

- SSH: run `ssh <host>`, for example `ssh ops-vm-swarm-mgr-1`.
- Docker: run `docker --context vultr <command>`. The `vultr` context uses SSH, so it uses the same rule.
- Tailnet status: run `orb -m fcc-net -u root tailscale status`.
- Stop: run `orb stop fcc-net`.

If `fcc-net` is stopped, the first `ssh` starts it. The first connection takes approximately 15 seconds.

If the status command shows `failed to connect to local tailscaled`, Tailscale in `fcc-net` is still starting. Wait 10 seconds and run it again.

## Limits

These tools do not read the SSH config. They work only when the app is on the freeCodeCamp tailnet:

- `kubectl` with the infra kubeconfigs.
- The tailnet Service URLs, for example Grafana, Portainer and Argo CD.

## Switch the Mac

1. In the Tailscale menu, select the freeCodeCamp account.
1. Do the work.
1. In the Tailscale menu, select the personal account.

While the app is on the freeCodeCamp tailnet, the Mac is not on the personal tailnet. The SSH rule then connects directly and does not use `fcc-net`.

## Log In Again

The key of `<device>` expires after approximately 180 days.

If `ssh` waits 60 seconds and shows `Connection closed by UNKNOWN port 65535`, run `orb -m fcc-net -u root tailscale status --json | jq -r .BackendState`:

- `NeedsLogin`: the login expired. Do the steps below.
- `Running`: the tailnet does not know that host. Check the host name.

To log in again, do these steps:

1. Run `orb -m fcc-net -u root tailscale up --force-reauth --hostname=<device> --accept-dns=true`.
1. Open the URL that the command shows.
1. Sign in with the GitHub account of the freeCodeCamp tailnet.
1. Run `orb -m fcc-net -u root tailscale status --json | jq -r '.User[(.Self.UserID|tostring)].LoginName'`. Make sure that it shows that GitHub account.

If it shows a different account, remove `<device>` in the admin console and do the steps again.

## How the Rule Works

```
Match host "*-vm-*" !exec "/usr/local/bin/tailscale status --json 2>/dev/null | /opt/homebrew/bin/jq -e '.BackendState == \"Running\" and .CurrentTailnet.Name == \"<work tailnet name>\"' >/dev/null"
  HostName %h.<work tailnet>.ts.net
  ProxyCommand ssh fcc-net@orb 'i=0; until tailscale ip -4 %h >/dev/null 2>&1; do i=$((i+1)); [ $i -ge 60 ] && exit 1; sleep 1; done; exec tailscale nc %h %p'
```

- The `exec` test is true when the app runs on the freeCodeCamp tailnet. Then the rule does not apply.
- `ssh fcc-net@orb` starts `fcc-net` when it is stopped.
- The loop waits until Tailscale in `fcc-net` knows the host, for 60 seconds at most.
- `tailscale nc` connects through Tailscale, so the guest DNS is not necessary.

Do not use `ProxyJump fcc-net@orb`. OrbStack resolves the host name before the guest network starts, so the first connection fails.

The SSH keys stay in the 1Password agent on the Mac. `fcc-net` only carries the TCP connection.

## Rebuild

Do these steps once, on a new Mac or after you delete `fcc-net`.

1. Run `orb create --isolated alpine:3.23 fcc-net`.
1. Install Tailscale from the Alpine edge repository:

   ```
   orb -m fcc-net -u root apk add \
     --repository=https://dl-cdn.alpinelinux.org/alpine/edge/community \
     tailscale tailscale-openrc
   ```

1. Run `orb -m fcc-net -u root rc-update add tailscale default`.
1. Run `orb restart fcc-net`.
1. Do the steps in [Log In Again](#log-in-again).
1. Run `chezmoi apply ~/.ssh/config_private`.
1. Run `ssh ops-vm-swarm-mgr-1 true`. The command exits with 0.
