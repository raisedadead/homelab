# Architecture Overview

One site. Remote access is through the Tailscale mesh VPN.

## Topology

```
┌─────────────────────────────────────┐
│           ARPIGESH (Primary)        │
│                                     │
│  ┌─────────────────────────────┐    │
│  │   DeskPi Super6C Cluster    │    │
│  │   6x Raspberry Pi CM4       │    │
│  │   (details TBD)             │    │
│  └─────────────────────────────┘    │
│                                     │
│  ┌─────────────────────────────┐    │
│  │   Standalone Raspberry Pi 5 │    │
│  │   hostname: home            │    │
│  │                             │    │
│  │   - Homebridge              │    │
│  │   - Home Assistant :8123    │    │
│  │   - Scrypted (paused)       │    │
│  │   - Tailscale               │    │
│  └─────────────────────────────┘    │
│                                     │
│  ┌─────────────────────────────┐    │
│  │   Nothing Phone 1           │    │
│  │   192.168.1.201             │    │
│  │   Android IP Webcam (RTSP)  │    │
│  │   LAN-only, no WAN egress   │    │
│  └─────────────────────────────┘    │
│                                     │
│  ┌─────────────────────────────┐    │
│  │   Apple TV (home hub)       │    │
│  │   HomeKit Secure Video      │    │
│  │   E2E -> iCloud+            │    │
│  └─────────────────────────────┘    │
│                                     │
└──────────────┬──────────────────────┘
               │
           Tailscale
          (MagicDNS)
```

## Home display: how it works

The Raspberry Pi runs Home Assistant and Homebridge. The frame starts independently. It currently shows **Coming soon**, not the live Home Assistant dashboard. Solid lines show what works today. Dashed lines show the planned read-only connection.

```mermaid
flowchart LR
    browser[Browser] -->|Edit dashboard| ha
    browser -->|Edit settings| hb
    subgraph pi[Raspberry Pi]
        ha[Home Assistant] --> haData[(Dashboard and device settings)]
        hb[Homebridge] --> hbData[(Settings and pairings)]
        ha -.->|Selected device state| gateway[Display gateway]
    end
    subgraph frame[Photo frame]
        power[Wall power] --> android[Android Home]
        android --> recovery[Recovery menu]
        recovery -->|Automatic startup| display[Native display]
        display -->|Top-right button| recovery
        recovery -->|Open stock app| stock[Frameo]
    end
    gateway -.->|Read-only snapshots| display
    mac[Mac] -->|Signed updates over ADB| android
    mac -->|Read selected states over SSH| ha
    mac -->|Temporary read-only view| monitor[Local browser]
```

### When power returns

Android starts **Home display** as its default Home app. The launcher tells the frame to dismiss its startup logo, briefly shows recovery controls, then opens the local screen. Neither Wi-Fi nor a connected Mac is required by the app. Frameo stays installed so you can switch back.

### Where changes live

Home Assistant and Homebridge save web edits on the Pi. Ansible manages the services without replacing those edits. Encrypted snapshots protect the saved settings. The frame app lives in Git and uses the same signing key for each update. ADB is for maintenance, not startup.

### How the dashboard will connect

The frame will initiate a connection to the Pi. The gateway will send a fresh snapshot of selected devices on connection, on change and after reconnection. Home Assistant credentials stay off the frame. The display will distinguish a lost connection from a device being off. This is a separate view of device state, not a copy of the dashboard layout edited in Home Assistant.

See the [home display runbook](runbooks/home-display.md) for editing, recovery and backups.

## Network Access

| Method | Pattern | Use Case |
|--------|---------|----------|
| Tailscale MagicDNS | `<hostname>` | Primary access |
| Tailscale FQDN | `<hostname>.<tailnet>.ts.net` | Explicit/scripting |
| Local mDNS | `<hostname>.local` | Same LAN only |

## Sites

- [Arpigesh](sites/arpigesh.md) - Primary site, home
