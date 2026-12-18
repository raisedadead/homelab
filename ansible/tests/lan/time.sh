#!/usr/bin/env bash
# No host ports, network uplink, time-setting capabilities or real time server.
set -euo pipefail
cd "$(dirname "$0")/../.."
endpoint=${DOCKER_HOST:-$(docker context inspect --format '{{.Endpoints.docker.Host}}')}
[[ $endpoint == unix://* ]] || { echo "Local Docker required" >&2; exit 1; }
image=alpine:3@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf
client=homeassistant/home-assistant:2026.12.2@sha256:03c0f60f78b6957be16883a996aca11ba3b8bb9cdde4110e6f926a85cdcb2c6d
lab=$(mktemp -d)
name="lan-time-${lab##*.}"
cleanup() {
    docker rm -f "$name" >/dev/null 2>&1 || :
    docker network rm "$name" >/dev/null 2>&1 || :
    rm -rf "$lab"
}
trap cleanup EXIT
common=(--pull=never --read-only --cap-drop ALL --security-opt no-new-privileges)
server=("${common[@]}" -v "$PWD/roles/services/lan/files/serve-time:/serve-time:ro" --entrypoint /bin/sh)
if docker run --rm --network none "${server[@]}" "$image" /serve-time 2>"$lab/cold"; then
    echo 'Unsynchronized cold boot must not serve time' >&2
    exit 1
fi
grep -q 'Waiting for a trusted host clock' "$lab/cold" || { cat "$lab/cold" >&2; exit 1; }
docker network create --internal "$name" >/dev/null
# Only the disposable container creates the test marker, never the host.
docker run -d --name "$name" --network "$name" --network-alias clock "${server[@]}" \
    --tmpfs /run:rw,noexec,nosuid,size=64k "$image" -ec \
    'mkdir -p /run/systemd/timesync; touch /run/systemd/timesync/synchronized; exec /bin/sh /serve-time' >/dev/null
docker run --rm -i "${common[@]}" --network "$name" --entrypoint python "$client" -IB - <<'PY'
import socket, struct, time

with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
    sock.settimeout(2)
    sock.connect(('clock', 123))
    now = int(time.time()) + 2208988800
    stamp = struct.pack('!II', now, 123456)
    sock.send(b'\x23' + bytes(39) + stamp)
    data = sock.recv(512)
    assert len(data) >= 48 and data[0] & 7 == 4 and data[24:32] == stamp
    assert data[0] >> 6 != 3 and 0 < data[1] < 16, 'NTP server reports unsynchronized time'
    assert abs(struct.unpack_from('!I', data, 40)[0] - now) < 3
print('NTP: refused cold boot, then served synchronized host time without WAN')
PY
