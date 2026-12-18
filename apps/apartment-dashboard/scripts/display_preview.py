"""Loopback-only display rehearsal with a fictional, in-memory HA conversation."""

import json
import logging
import threading
from contextlib import contextmanager
from itertools import cycle

from websockets.exceptions import ConnectionClosed
from websockets.sync.server import serve

from scripts.display_assets import ROOT, asset
from scripts.ha_feed import snapshots

# Never propagate raw handshake errors (which can include arbitrary request text).
_logger = logging.getLogger(__name__)
_logger.propagate = False
_logger.addHandler(logging.NullHandler())


class FictionalHA:
    areas = ({'area_id': 'loft', 'name': 'Loft'}, {'area_id': 'studio', 'name': 'Studio'},
             {'area_id': 'garden', 'name': 'Winter garden'})
    entries = (
        {'id': 'a', 'entity_id': 'light.arc', 'name': 'Arc lamp', 'area_id': 'loft'},
        {'id': 'b', 'entity_id': 'light.globe', 'name': 'Globe', 'area_id': 'loft'},
        {'id': 'c', 'entity_id': 'media_player.radio', 'name': 'Radio', 'area_id': 'loft',
         'device_class': 'speaker'},
        {'id': 'd', 'entity_id': 'light.desk', 'name': 'Drafting table', 'area_id': 'studio'},
        {'id': 'e', 'entity_id': 'light.fern', 'name': 'Fern shelf', 'area_id': 'garden'},
        {'id': 'f', 'entity_id': 'light.path', 'name': 'Path lights', 'area_id': 'garden'},
    )
    events = (
        {'a': {
            'light.arc': {'s': 'on', 'a': {'brightness': 204, 'color_temp_kelvin': 2800}},
            'light.globe': {'s': 'off'},
            'media_player.radio': {'s': 'playing', 'a': {'volume_level': 0.35, 'is_volume_muted': False}},
            'light.desk': {'s': 'on', 'a': {'brightness': 153, 'color_temp_kelvin': 4100}},
            'light.fern': {'s': 'on', 'a': {'brightness': 102, 'rgb_color': [255, 154, 97]}},
            'light.path': {'s': 'off'},
        }},
        {'c': {'light.globe': {'+': {'s': 'on', 'a': {'brightness': 255, 'rgb_color': [92, 176, 255]}}}}},
        {'c': {'light.arc': {'+': {'s': 'off'}, '-': {'a': ['brightness']}},
               'light.path': {'+': {'s': 'on', 'a': {'brightness': 51}}}}},
    )

    def __init__(self):
        self.reply = {'type': 'auth_required'}
        self.changes = iter(self.events)

    def send(self, wire):
        request = json.loads(wire)
        if request['type'] == 'auth':
            self.reply = {'type': 'auth_ok'}
            return
        results = {'config/area_registry/list': self.areas, 'config/device_registry/list': [],
                   'config/entity_registry/list': self.entries, 'subscribe_entities': None}
        if request['type'] == 'subscribe_entities':
            if request['entity_ids'] != [entry['entity_id'] for entry in self.entries]:
                raise ValueError('Unexpected fixture subscription')
            self.subscription = request['id']
        self.reply = {'type': 'result', 'id': request['id'], 'success': True, 'result': results[request['type']]}

    def recv(self, *, timeout):
        if self.reply:
            reply, self.reply = self.reply, None
            return json.dumps(reply)
        return json.dumps({'type': 'event', 'id': self.subscription, 'event': next(self.changes)})


def fixture():
    stream = snapshots(FictionalHA(), None)
    roster, initial = next(stream)
    frames = [json.dumps(initial)]
    for _ in FictionalHA.events[1:]:
        frames.append(json.dumps(next(stream)[1]))
    devices = [{k: d[k] for k in ('id', 'room', 'name', 'audio')} for d in roster.devices]
    for device, icon in zip(devices, ['floorLamp', 'ceiling', 'speaker', 'panelLight', 'wall', 'bulb'], strict=True):
        device['icon'] = icon
    # Radio and path lights deliberately have no marker.
    pins = [{'id': devices[i]['id'], 'x': x, 'y': y}
            for i, x, y in [(0, .17, .28), (1, .36, .74), (3, .76, .25), (4, .74, .76)]]
    # Match the three interiors in tests/fixtures/display.svg, excluding walls.
    def region(left, top, right, bottom):
        return [[[x / 800, y / 500] for x, y in (
            (left, top), (right, top), (right, bottom), (left, bottom),
        )]]

    regions = {
        devices[0]['room']: region(31, 31, 414, 469),
        devices[3]['room']: region(426, 31, 769, 238),
        devices[4]['room']: region(426, 250, 769, 469),
    }
    icons = {devices[0]['room']: 'sofa', devices[3]['room']: 'desk'}
    return json.dumps({
        'version': 1, 'rooms': [{'id': key, 'name': name, 'icon': icons.get(key, 'room')}
                                for key, name in roster.room_names.items()],
        'devices': devices, 'plan': {'pins': pins, 'layers': {'regions': regions, 'spill': {}}},
    }), frames


@contextmanager
def preview(port=0, *, interval: float = 4):
    roster, frames = fixture()
    stopping = threading.Event()

    def stream(ws):
        try:
            for frame in cycle(frames):
                if stopping.is_set():
                    return
                ws.send(frame)
                try:
                    ws.recv(timeout=interval)
                except TimeoutError:
                    continue
                ws.close(1008)
                return
        except ConnectionClosed:
            return

    def route(ws, request):
        # websockets only parses bodyless GET requests, before this callback.
        headers = request.headers
        origins = headers.get_all('Origin')
        if headers.get_all('Host') != [host] or (origins and origins != [origin]):
            return ws.respond(403, 'Forbidden')
        if request.path == '/v1':
            if not origins or 'Upgrade' not in headers:
                return ws.respond(403, 'Forbidden')
            return None
        if 'Upgrade' in headers:
            return ws.respond(403, 'Forbidden')
        if request.path == '/roster.json':
            content, mime = roster, 'application/json'
        elif request.path == '/plan.svg':
            content, mime = (ROOT / 'tests/fixtures/display.svg').read_text(), 'image/svg+xml'
        elif item := asset(request.path):
            content, mime = item
            if request.path == '/':
                content = content.replace('<html lang="en"', '<html lang="en" data-preview', 1)
        else:
            return ws.respond(404, 'Not found')
        response = ws.respond(200, content)
        del response.headers['Content-Type']
        response.headers['Content-Type'] = mime + '; charset=utf-8'
        return response

    def protect(ws, request, response):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Cross-Origin-Resource-Policy'] = 'same-origin'
        response.headers['Content-Security-Policy'] = (
            "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self'; "
            f"connect-src 'self' ws://{host}/v1; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        )

    server = serve(stream, '127.0.0.1', port, process_request=route, process_response=protect,
                   server_header=None, compression=None, max_size=256, open_timeout=5, close_timeout=1,
                   logger=_logger)
    port = server.socket.getsockname()[1]
    host = f'127.0.0.1:{port}'
    origin = f'http://{host}'
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield port
    finally:
        stopping.set()
        server.shutdown()
        thread.join()


if __name__ == '__main__':
    with preview(4174) as port:
        print(f'Fictional display: http://127.0.0.1:{port}/', flush=True)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
