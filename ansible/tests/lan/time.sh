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
clock=
cleanup() {
    docker rm -f "$name" >/dev/null 2>&1 || :
    docker network rm "$name" >/dev/null 2>&1 || :
    if [[ -n $clock ]]; then docker volume rm "$clock" >/dev/null; fi
    rm -rf "$lab"
}
trap cleanup EXIT
common=(--pull=never --read-only --cap-drop ALL --security-opt no-new-privileges)
server=("${common[@]}" -v "$PWD/roles/services/lan/files/serve-time:/serve-time:ro" --entrypoint /bin/sh)
docker run --rm -i --network none "${server[@]}" --tmpfs /run:rw,noexec,nosuid,size=64k "$image" -es <<'SH'
reject() {
    if timeout 2 sh /serve-time 2>/run/error || ! grep -q 'Waiting for a trusted host clock' /run/error; then
        echo "Expected clock rejection: $1" >&2
        cat /run/error >&2
        exit 1
    fi
}
mkdir -p /run/systemd/timesync
cd /run/systemd/timesync
export TIMESYNC_UID=0
reject cold
mkdir synchronized
reject directory
rmdir synchronized
touch synchronized
unset TIMESYNC_UID
reject unpinned
export TIMESYNC_UID=00
reject malformed
TIMESYNC_UID=4242
reject wrong-owner
TIMESYNC_UID=0
chmod 0664 synchronized
reject group-writable
chmod 0646 synchronized
reject world-writable
chmod 0644 synchronized
mv synchronized target
ln -s target synchronized
reject symlink
rm synchronized
mv target synchronized
boot=$(awk '$1 == "btime" {print $2; exit}' /proc/stat)
touch -d "@$((boot - 10))" synchronized
reject previous-boot
touch -d "@$(($(date +%s) + 3600))" synchronized
reject future
SH

docker network create --internal "$name" >/dev/null
clock=$(docker volume create)
for owner in 0 4242; do
    # Only the networkless fixture can write the marker or change its owner.
    docker run --rm --network none "${common[@]}" --cap-add CHOWN -v "$clock:/clock" \
        --entrypoint sh "$image" -ec 'touch /clock/synchronized; chown "$1" /clock/synchronized' sh "$owner"
    docker run -d --name "$name" --network "$name" --network-alias clock "${server[@]}" \
        -v "$clock:/run/systemd/timesync:ro" -e "TIMESYNC_UID=$owner" "$image" /serve-time >/dev/null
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
PY
    docker rm -f "$name" >/dev/null
done
echo 'NTP: rejected unsafe clocks; served pinned root and non-root markers without WAN'
