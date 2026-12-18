# Architecture Overview

## Topology

The Pi hosts containerized services. Clients use the local network or an authorized Tailscale connection. Office uses a dedicated SSH tunnel rather than a public listener.

## Home display: how it works

The editable Home Assistant dashboard remains a separate fallback. Dashed lines show the [Office connection](../apps/apartment-dashboard/README.md#office-on-a-mac). The offline frame starts independently.

```mermaid
flowchart LR
    browser[Browser] -->|Edit dashboard| ha
    browser -->|Edit settings| hb
    subgraph pi[Raspberry Pi]
        ha[Home Assistant] --> haData[(Dashboard and device settings)]
        hb[Homebridge] --> hbData[(Settings and pairings)]
        ha -.->|Selected readings| gateway[Office]
        gateway -.->|Approved light commands| ha
    end
    subgraph frame[Photo frame]
        power[Wall power] --> android[Android Home]
        android --> recovery[Recovery menu]
        recovery -->|Automatic startup| display[Native display]
        display -->|Top-right button| recovery
        recovery -->|Open stock app| stock[Frameo]
    end
    mac[Mac laptop] -->|Signed updates over ADB| android
    mac -.->|Ego via SSH tunnel| gateway
```

### When power returns

When **Home display** is the default Android Home app, it briefly shows recovery controls, then opens the local screen without Wi-Fi or a connected Mac. Keep Frameo installed so you can switch back.

### Where changes live

Home Assistant saves UI and CLI edits on the Pi. Ansible manages the services without replacing saved dashboards, Homebridge settings or Apple Home pairings. Keep private layout inputs and encrypted backups outside Git. The frame uses the same signing key for each update. ADB is for maintenance, not startup.

### How the dashboard will connect

Office uses one always-on Compose service on Pi loopback, with `restart: unless-stopped`. The laptop opens a temporary SSH tunnel and pairs in Ego. Closing the tunnel leaves the service running. The gateway keeps HA credentials on the Pi, limits controls to verified Office lights and discards pending commands on reconnect. Speaker status requires separate identity verification.

See the [home display runbook](runbooks/home-display.md) for editing, recovery and backups.

## Network Access

| Method | Pattern | Use Case |
|--------|---------|----------|
| Tailscale MagicDNS | `<hostname>` | Primary access |
| Tailscale FQDN | `<hostname>.<tailnet>.ts.net` | Explicit/scripting |
| Local mDNS | `<hostname>.local` | Same LAN only |

## Sites

- [Site guide](sites/arpigesh.md) - Hosts and services
