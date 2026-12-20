# Architecture

## Direct LAN access

Debian runs host functions such as Wi-Fi, SSH and time sync. Stay with Docker Compose, not Kubernetes. Discovery and HomeKit pairing stay on the LAN, outside any web proxy.

```mermaid
flowchart LR
    accTitle: Direct LAN connections from the Mac
    accDescr: The Mac reached Home Assistant over HTTP and the Homebridge TLS listener, without verifying the Homebridge UI.
    mac["Mac on the LAN"] -->|"HTTP 8123"| ha["Home Assistant"]
    mac -->|"HTTPS 8581"| hb["Homebridge admin UI"]
```

The arrows show direct connections, not successful login or trust checks. The [site guide](sites/arpigesh.md) records what worked and the separate LAN HTTPS target.

## Proposed service access — not deployed

```mermaid
flowchart LR
    accTitle: Proposed service access, household DNS and optional exit routing
    accDescr: LAN clients use Caddy with DNS-01 certificates. Away clients use separate private Serve ports for Home Assistant and Homebridge admin. The Pi runs the Compose apps with persistent data and issuer state. The router alone handles household DNS, exact service records and the Pi reservation. Pi exit routing stays blocked pending non-Pi DNS proof, including for optional Apple TV use away.
    subgraph access["Service access"]
        lan["LAN clients"] -->|"HTTPS: homeassistant.lan.&lt;domain&gt; or homebridge.lan.&lt;domain&gt;"| caddy
        away["Approved devices away"] -->|"HA HTTPS port"| serveha
        away -->|"Admin HTTPS port"| servehb
        subgraph pi["Pi"]
            serveha["Private Serve: HA"] -->|"Loopback HTTP"| ha
            servehb["Private Serve: admin"] --> admin
            subgraph apps["Compose: persistent app data and Caddy issuer state"]
                caddy["Caddy LAN: ACME DNS-01"] -->|"Trusted: loopback HTTP"| ha["Home Assistant"]
                caddy -->|"Admin: verified loopback TLS"| hb["Homebridge admin"]
                admin["Caddy admin loopback"] -->|"Verified loopback TLS"| hb
            end
        end
    end
    subgraph dns["Household DNS"]
        clients["LAN clients"] --> router["Router: ordinary DNS, exact service records, Pi IPv4 reservation"]
        router --> records["Exact LAN answers: homeassistant.lan.&lt;domain&gt; and homebridge.lan.&lt;domain&gt;"]
    end
    subgraph exit["Optional exit routing"]
        opted["Approved away devices, optionally Apple TV"] -.->|"Only after non-Pi DNS proof"| blocked["Pi exit: blocked"]
    end
```

The router remains the household resolver. If it cannot answer the two exact service names locally, leave the existing setup in place. The Pi is neither primary nor secondary DNS. Away service access does not use an exit node or subnet routing. See the [LAN proposal](sites/arpigesh.md#lan-https-target--not-deployed), [tailnet gates](reference/tailscale.md#serve) and [trial retirement runbook](runbooks/retire-trial.md).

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
