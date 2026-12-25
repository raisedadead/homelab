# Architecture

This page shows how the parts of the homelab fit.

## Service access

Debian runs host functions such as Wi-Fi, SSH and time sync. Stay with Docker Compose, not Kubernetes. Discovery and HomeKit pairing stay on the LAN, outside any web proxy.

```mermaid
flowchart LR
    accTitle: Service access at home and over Tailscale
    accDescr: A phone or laptop at home with Tailscale off asks the router and public DNS for the name, then connects over HTTPS to Traefik on the Pi. Traefik connects to Home Assistant, Homebridge and the landing page on loopback, and uses HTTP port 8080 for the landing page. A phone or laptop with Tailscale on asks dnsmasq on the Pi for the name, then connects over HTTPS to Traefik through Tailscale. Apple Home connects to Homebridge directly, with no proxy.
    client["Phone or laptop at home, Tailscale off"] -->|"Looks up the name"| dns["Router and public DNS"]
    client -->|"HTTPS"| traefik
    remote["Phone or laptop, Tailscale on"] -->|"Looks up the name"| dnsmasq
    remote -->|"HTTPS over Tailscale"| traefik
    subgraph pi["Pi"]
        dnsmasq["dnsmasq, on Tailscale only"]
        traefik["Traefik"] -->|"Loopback HTTP 8123"| ha["Home Assistant"]
        traefik -->|"Loopback HTTPS 8581"| hb["Homebridge"]
        traefik -->|"Loopback HTTP 8080"| landing["Landing page"]
    end
    apple["Apple Home"] -->|"HomeKit, no proxy"| hb
```

The Pi is a DNS server for its own names on Tailscale, and not for the home. The direct ports stay open at home. See the [HTTPS names](runbooks/https-names.md) and [Away access](runbooks/away-access.md) runbooks.

## Restore order

1. Verify the full app backups.
2. Rebuild the Pi.
3. Restore the app mounts.
4. Start the apps.
5. Verify the data and pairings.

Git owns provisioning, not the running app data. Follow the [rebuild runbook](runbooks/bootstrap.md#rebuild-an-existing-host) for a full restore; [encrypted snapshots](reference/home-assistant.md#encrypted-snapshots) are for configuration recovery.
