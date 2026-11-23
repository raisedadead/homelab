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
│  │   Standalone CM4            │    │
│  │   hostname: home            │    │
│  │                             │    │
│  │   - Homebridge              │    │
│  │   - Scrypted :10443         │    │
│  │     (RTSP -> HomeKit + HSV) │    │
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

## Network Access

| Method | Pattern | Use Case |
|--------|---------|----------|
| Tailscale MagicDNS | `<hostname>` | Primary access |
| Tailscale FQDN | `<hostname>.<tailnet>.ts.net` | Explicit/scripting |
| Local mDNS | `<hostname>.local` | Same LAN only |

## Sites

- [Arpigesh](sites/arpigesh.md) - Primary site, home
