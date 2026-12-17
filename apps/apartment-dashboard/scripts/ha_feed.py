"""Project a scoped Home Assistant subscription onto a fixed dashboard roster."""

import json
from dataclasses import dataclass
from hashlib import sha256
from itertools import count


@dataclass(slots=True, repr=False)
class Roster:
    room_names: dict[str, str]
    devices: list[dict]


def _object(value):
    if not isinstance(value, dict):
        raise TypeError('Expected a Home Assistant object')
    return value


def _array(value):
    if not isinstance(value, list):
        raise TypeError('Expected a Home Assistant array')
    return value


def _receive(ws, kind, number=None, timeout: int | None = 15):
    wire = ws.recv(timeout=timeout)
    try:
        message = json.loads(wire)
    except (ValueError, RecursionError):
        raise ValueError('Invalid Home Assistant JSON') from None
    if not isinstance(message, dict) or message.get('type') != kind or message.get('id') != number:
        raise ValueError(f'Expected Home Assistant {kind}')
    return message


def _key(value):
    if not isinstance(value, str) or not value:
        raise ValueError('Missing Home Assistant registry identity')
    return sha256(value.encode()).hexdigest()[:12]


def _visible(entry):
    return not entry.get('hidden_by') and not entry.get('disabled_by')


def _label(*names, fallback):
    for name in names:
        if isinstance(name, str):
            name = name.strip()
            if name and not name.startswith(('light.', 'media_player.')):
                return name
    return fallback


def _subscribe(ws, roster):
    numbers = count(1)

    def request(command, **params):
        number = next(numbers)
        ws.send(json.dumps({'id': number, 'type': command, **params}))
        reply = _receive(ws, 'result', number)
        if reply.get('success') is not True:
            raise ValueError(f'Home Assistant {command} failed')
        return number, reply.get('result')

    def registry(kind):
        _, entries = request(f'config/{kind}_registry/list')
        return map(_object, _array(entries))

    areas = {area['area_id']: area['name'] for area in registry('area')}
    devices = {device['id']: device for device in registry('device')}
    fixed = {d['id']: d for d in roster.devices} if roster is not None else None
    candidates = {}
    missing = {}
    for entry in registry('entity'):
        entity = entry['entity_id']
        if not isinstance(entity, str):
            raise TypeError('Invalid Home Assistant entity')
        domain, _, suffix = entity.partition('.')
        if not suffix or domain not in ('light', 'media_player') or not _visible(entry):
            continue
        if devices.get(entry.get('device_id'), {}).get('disabled_by'):
            continue
        audio = domain == 'media_player'
        key = 'd' + _key(entry.get('id'))
        if fixed is not None and (key not in fixed or fixed[key]['audio'] != audio):
            continue
        if entity in candidates:
            raise ValueError('Ambiguous Home Assistant entity')
        candidates[entity] = (entry, key, audio)
        if audio and 'device_class' not in entry and 'original_device_class' not in entry:
            missing[entity] = None

    # HA's partial registry omits class fields. Never subscribe to discover a class.
    if missing:
        _, result = request('config/entity_registry/get_entries', entity_ids=list(missing))
        details = _object(result)
        for entity in missing:
            missing[entity] = details.get(entity)

    current = roster if roster is not None else Roster({}, [])
    targets = {}
    seen = set()
    for entity, (entry, key, audio) in candidates.items():
        if audio:
            detail = missing.get(entity, entry)
            if detail is None or not _visible(_object(detail)):
                continue
            if detail.get('id') != entry['id'] or detail.get('entity_id') != entity:
                continue
            if (detail.get('device_class') or detail.get('original_device_class')) != 'speaker':
                continue
        if key in seen:
            raise ValueError('Ambiguous Home Assistant registry identity')
        seen.add(key)
        targets[entity] = (key, audio)
        if fixed is not None:
            continue
        device = devices.get(entry.get('device_id'), {})
        area = entry.get('area_id') or device.get('area_id')
        room = 'r' + _key(area) if area in areas else 'unassigned'
        current.room_names[room] = _label(areas.get(area), fallback='Unassigned')
        name = _label(entry.get('name'), device.get('name_by_user'), entry.get('original_name'),
                      device.get('name'), fallback='Speaker' if audio else 'Light')
        prefix = current.room_names[room] + ' '
        if name.casefold().startswith(prefix.casefold()):
            name = name[len(prefix):]
        icon = 'speaker' if audio else 'lamp' if 'lamp' in name.casefold() else 'bulb'
        current.devices.append({'id': key, 'room': room, 'name': name, 'audio': audio, 'icon': icon})

    # An empty entity_ids list means *all* states to HA.
    if not targets:
        raise ValueError('No eligible lights or speakers')
    number, _ = request('subscribe_entities', entity_ids=list(targets))
    return current, targets, number


def _percent(value, maximum):
    if type(value) in (int, float) and 0 <= value <= maximum:
        return round(100 * value / maximum)
    return None


def _record(key, audio, state):
    power = state.get('s')
    if power in (None, 'unknown', 'unavailable'):
        return {'id': key, 'availability': power or 'unknown'}
    record = {'id': key, 'availability': 'available'}
    if audio:
        muted = state.get('is_volume_muted')
        record.update(playback=power if power in ('playing', 'paused', 'idle', 'off') else None,
                      volume=_percent(state.get('volume_level'), 1),
                      muted=muted if isinstance(muted, bool) else None)
    else:
        record.update(on=power == 'on' if power in ('on', 'off') else None,
                      brightness=_percent(state.get('brightness'), 255))
        kelvin = state.get('color_temp_kelvin')
        rgb = state.get('rgb_color')
        if type(kelvin) is int and kelvin > 0 and state.get('color_mode') in ('color_temp', None):
            record['kelvin'] = kelvin
        elif isinstance(rgb, list) and len(rgb) == 3 and all(type(c) is int and 0 <= c <= 255 for c in rgb):
            record['rgb'] = rgb
    return record


_LIGHT = ('brightness', 'color_mode', 'color_temp_kelvin', 'rgb_color')
_AUDIO = ('volume_level', 'is_volume_muted')


def _patch(state, audio, added, removed):
    fields = _AUDIO if audio else _LIGHT
    if 's' in added:
        state['s'] = added['s']
    if not isinstance(state.get('s'), str):
        raise TypeError('Missing Home Assistant entity state')
    touched = 's' in added
    if 'a' in removed:
        for field in _array(removed['a']):
            if field in fields:
                state.pop(field, None)
                touched = True
    if 'a' in added:
        attrs = _object(added['a'])
        for field in fields:
            if field in attrs:
                state[field] = attrs[field]
                touched = True
    return touched


def _apply(event, targets, states, records, initial):
    if (initial and 'a' not in event) or not any(k in event for k in ('a', 'c', 'r')):
        raise ValueError('Expected Home Assistant entity states')
    changed = False
    for kind in ('a', 'c', 'r'):
        if kind not in event:
            continue
        updates = _array(event[kind]) if kind == 'r' else _object(event[kind])
        for entity in updates:
            if entity not in targets:
                continue
            key, audio = targets[entity]
            if kind == 'r':
                states.pop(key, None)
                state = {}
            elif kind == 'a':
                state = states[key] = {}
                _patch(state, audio, _object(updates[entity]), {})
            else:
                if key not in states:
                    raise ValueError('Home Assistant delta without a base state')
                state = states[key]
                delta = _object(updates[entity])
                if not _patch(state, audio, _object(delta.get('+', {})), _object(delta.get('-', {}))):
                    continue
            record = _record(key, audio, state)
            if record != records[key]:
                records[key] = record
                changed = True
    return changed


def snapshots(ws, token, roster=None):
    """Yield (fixed roster, full records) on initial sync and visible changes."""
    _receive(ws, 'auth_required')
    ws.send(json.dumps({'type': 'auth', 'access_token': token}))
    del token
    _receive(ws, 'auth_ok')
    try:
        roster, targets, number = _subscribe(ws, roster)
    except (KeyError, TypeError):
        raise ValueError('Invalid Home Assistant registry') from None
    states = {}
    records = {d['id']: {'id': d['id'], 'availability': 'unknown'} for d in roster.devices}
    initial = True
    while True:
        # After startup only the WebSocket transport's pings supervise a quiet home.
        event = _receive(ws, 'event', number, 15 if initial else None).get('event')
        try:
            changed = _apply(_object(event), targets, states, records, initial)
        except TypeError:
            raise ValueError('Invalid Home Assistant state update') from None
        del event
        if initial or changed:
            yield roster, list(records.values())
        initial = False
