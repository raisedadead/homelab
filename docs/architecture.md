# Architecture

## Service access at home

Debian runs host functions such as Wi-Fi, SSH and time sync. Stay with Docker Compose, not Kubernetes. Discovery and HomeKit pairing stay on the LAN, outside any web proxy.

```mermaid
flowchart LR
    accTitle: Service access on the home network
    accDescr: A phone or laptop at home asks the router and public DNS for the name, then connects over HTTPS to Traefik on the Pi. Traefik connects to Home Assistant, Homebridge and the landing page on loopback, and uses HTTP port 8080 for the landing page. Apple Home connects to Homebridge directly, with no proxy.
    client["Phone or laptop at home"] -->|"Looks up the name"| dns["Router and public DNS"]
    client -->|"HTTPS"| traefik
    subgraph pi["Pi"]
        traefik["Traefik"] -->|"Loopback HTTP 8123"| ha["Home Assistant"]
        traefik -->|"Loopback HTTPS 8581"| hb["Homebridge"]
        traefik -->|"Loopback HTTP 8080"| landing["Landing page"]
    end
    apple["Apple Home"] -->|"HomeKit, no proxy"| hb
```

The Pi is not a DNS server for the home. The direct ports stay open at home. See the [HTTPS names runbook](runbooks/https-names.md).

## Restore order

```mermaid
flowchart LR
    accTitle: Pi rebuild and restore order
    accDescr: Verify backups before rebuilding the Pi. Restore all app data before starting services, then verify data and pairings.
    backup["Verify full app backups"] --> host["Rebuild the Pi"]
    host --> mounts["Restore app mounts"]
    mounts --> start["Start the apps"]
    start --> verify["Verify data and pairings"]
```

Git owns provisioning, not the running app data. Follow the [rebuild runbook](runbooks/bootstrap.md#rebuild-an-existing-host) for a full restore; [encrypted snapshots](reference/home-assistant.md#encrypted-snapshots) are for configuration recovery.
