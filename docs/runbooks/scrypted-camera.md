# Scrypted camera

Use private site settings for the camera reservation, Scrypted admin URL and deployment target.

## Isolate the camera

- Block camera internet access over IPv4 and IPv6. Disable cellular and other uplinks. Keep RTSP on the LAN; no port forwarding, NAT exposure or public tunnels. Use Tailscale only for administration, not streaming. Never expose Scrypted through cloudflared.
- Use only HomeKit for remote viewing and end-to-end encrypted HomeKit Secure Video (HSV) for cloud recording. Check iCloud+ camera capacity and a **Connected** home hub in **Home Settings → Home Hubs & Bridges**.

1. Verify the router's camera reservation, not just its current lease. In [IP Webcam](https://play.google.com/store/apps/details?id=com.pas.webcam), grant camera and microphone access only. Set local RTSP to H.264 with audio and unique stream credentials. Keep streaming off until isolation is in place. For continuous use, provide power, set battery mode to **Unrestricted** and keep the app in the foreground.
2. Set up firewall rules or a filtered VLAN manually. The play does not configure the camera, reservation or firewall. Allow Scrypted to initiate RTSP and receive replies. Check counters and confirm attempted camera internet access is blocked on both IP versions before starting the stream.
3. From an authorized LAN client, open the stream in VLC. Get the port and path from the app; enter credentials at the prompt, not in the URL. Verify H.264 and audio. Check for forwarded WAN traffic during streaming and motion. Stop and fix isolation if any reaches the internet.

## Deploy Scrypted

The target needs `scrypted_stack` membership or `scrypted` in `deploy_apps`; a host limit and tag do not enable the role. For a rebuild, [verify and restore the full stopped bind mount](bootstrap.md#restore-app-data-before-first-start) for `/server/volume` before first start. Skip this play if bootstrap already deployed it.

From `ansible/`, set `INVENTORY` and `TARGET` for the single host. [Strict SSH](bootstrap.md#strict-ansible-ssh) applies. On a new or rebuilt host, also add `-e "ansible_host=${LAN_ADDRESS:?}"` with the address from [First contact](bootstrap.md#2-first-contact-over-the-lan).

```sh
ansible-playbook -i "${INVENTORY:?}" playbooks/apps.yml -l "${TARGET:?}" -t scrypted
```

Verify the private HTTPS admin certificate before signing in. On a rebuild, check the existing login, camera, plugins and HomeKit pairing. If any are missing, stop and inspect the restored mount; do not set up or pair again.

## Set up a fresh installation

1. Create the admin login. Install `@scrypted/rtsp`, `@scrypted/rebroadcast`, `@scrypted/prebuffer-mixin` and `@scrypted/homekit`. Add the camera with verified RTSP settings. Prefer Digest if supported and check that any substream is H.264.
2. Enable rebroadcast and prebuffering for pre-event footage. Enable HomeKit **Accessory Mode** and pair the camera in the Home app. Keep the QR and manual setup codes private. If discovery fails, check local connectivity and mDNS, not internet port access.
3. In the Home app's **Stream & Recording** settings, enable motion recording and set zones and notifications. For optional audio events, enable and tune a Scrypted audio detection mixin and configure Home notifications.

## Verify remote viewing

Confirm there are no forwards or public tunnels. On an authorized phone, turn Wi-Fi and VPN off. On cellular, check live view in Home, trigger motion and check the notification and HSV clip. Remote playback is not proof of camera isolation.

Keep a private password-manager copy of stream credentials and keep Scrypted volume backups on private encrypted storage. Never put credentials in Git or shell history.
