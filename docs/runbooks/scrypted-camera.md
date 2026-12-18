# Scrypted camera

Use the private site configuration for the camera reservation, Scrypted admin URL and deployment target.

## Privacy Invariants

- **V1:** Block all camera internet access, including cellular and IPv6.
- **V2:** Keep RTSP on the LAN. Never forward ports or expose the feed through NAT.
- **V3:** Use only HomeKit for remote viewing and end-to-end encrypted HomeKit Secure Video (HSV) for cloud recording.
- **V4:** Use Tailscale for administration only, never for stream transport.
- **V5:** Never expose Scrypted through cloudflared.

## Phase 0 - Prereqs

1. Confirm the iCloud+ plan supports the required number of HSV cameras. In the Home app, check **Home Settings > Home Hubs & Bridges** for a **Connected** hub.
1. Reserve the camera address on the router using its network interface's MAC address. Verify the reservation, not just the current lease.
1. Prepare the camera app before isolation. Keep streaming off until the network controls are in place.

## Phase 1 - IP Webcam (camera phone)

1. For [IP Webcam on Android](https://play.google.com/store/apps/details?id=com.pas.webcam), grant camera and microphone access only. Deny location.
1. Under **Connection settings > Local broadcasting**, select RTSP, H.264 video and audio. Set unique stream credentials.
1. For continuous streaming, provide power, set the app's battery mode to **Unrestricted** and keep the app in the foreground.

## Phase 2 - Isolation (invariant V1)

Disable cellular data and other uplinks. Use a gateway firewall rule or isolated VLAN to deny camera traffic to the internet on both IPv4 and IPv6. Allow Scrypted to initiate RTSP connections to the camera and receive replies.

### Verify zero egress (V1)

1. Check the gateway's outbound rules and counters. Confirm that an attempted internet connection from the camera is blocked. Stop if it succeeds.
1. Start the camera server and read the RTSP port and path from the app. From an authorized LAN client, open `rtsp://<camera-address>:<port>/<path>` in **VLC > Open Network Stream**. Enter credentials at the prompt, not in the URL. Confirm H.264 video and audio.
1. Monitor gateway forwarding logs during streaming and motion. Distinguish blocked attempts from forwarded traffic. If any camera traffic reaches the WAN, stop streaming and correct isolation before proceeding.

## Phase 3 - Deploy Scrypted

1. Confirm the intended host belongs to `scrypted_stack` in private inventory. For a rebuild, locate the encrypted backup of the persistent volume before provisioning a new instance.
1. From `ansible/`, set `INVENTORY` to the inventory path and `TARGET` to that single host. Limit the play to Scrypted:

   ```sh
   ansible-playbook -i "${INVENTORY:?}" playbooks/apps.yml -l "${TARGET:?}" -t scrypted
   ```

1. Open the private HTTPS admin URL. Verify the certificate before signing in. Create the admin login only on a fresh installation.
1. In **Plugins**, install `@scrypted/rtsp`, `@scrypted/rebroadcast`, `@scrypted/prebuffer-mixin` and `@scrypted/homekit`.
1. Add the camera in the RTSP plugin using the verified stream settings and credentials. Prefer Digest over Basic if supported. Add any substream and confirm H.264.
1. Enable rebroadcast and prebuffering for pre-event footage. Enable HomeKit in **Accessory Mode** to pair the camera individually.

## Phase 4 - HomeKit + HSV

1. In Scrypted, open the camera's **HomeKit Settings**. In the Home app, choose **Add Accessory** and scan the QR code or enter the manual setup code. Keep both private.
1. If discovery fails, check local connectivity and mDNS between Scrypted and the home hub. Do not open internet-facing ports.
1. In the Home app, open the camera's **Stream & Recording** settings and enable recording on motion. Configure activity zones and notifications.

## Phase 5 - Remote verify

Check that no port forwards or public tunnels expose the camera or Scrypted. On an authorized phone, turn off Wi-Fi and disconnect any VPN. Over cellular, confirm live view in the Home app, trigger motion and check the notification and recorded HSV clip. Remote playback alone does not verify isolation.

## Phase 6 - Audio detection (optional)

Enable an audio detection mixin on the camera in Scrypted, tune its threshold and configure sensor notifications in the Home app.

## Credentials

Store stream credentials in the camera app and Scrypted camera settings. Keep a recovery copy in the private password manager. Protect backups of the Scrypted `volume/`, which contains camera settings. Never put credentials in tracked files, shell history or logs.
