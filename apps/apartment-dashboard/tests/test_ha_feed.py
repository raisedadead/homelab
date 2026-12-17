import json
import unittest
from hashlib import sha256

from scripts.ha_feed import snapshots

LIGHT = {'entity_id': 'light.private', 'id': 'entry-1', 'device_id': 'fixture'}
PLAYER = {'entity_id': 'media_player.private', 'id': 'entry-2', 'area_id': 'north'}
SPEAKER = {**PLAYER, 'original_device_class': 'speaker'}


class Socket:
    """Script the HA wire protocol without a network or websockets dependency."""

    def __init__(self, entries, *events, extended=None):
        self.commands = []
        self.timeouts = []
        self.replies: list[dict] = [{'type': 'auth_required'}, {'type': 'auth_ok'}]
        results = [
            [{'area_id': 'north', 'name': 'Studio'}, {'area_id': 'unused', 'name': 'Private'}],
            [{'id': 'fixture', 'area_id': 'north', 'name_by_user': 'Studio Pendant'}],
            entries,
        ]
        if extended is not None:
            results.append(extended)
        results.append(None)
        for number, result in enumerate(results, 1):
            self.replies.append({'id': number, 'type': 'result', 'success': True, 'result': result})
        for event in events:
            self.replies.append({'id': len(results), 'type': 'event', 'event': event})

    def recv(self, *, timeout):
        self.timeouts.append(timeout)
        if not self.replies:
            raise ConnectionResetError
        return json.dumps(self.replies.pop(0))

    def send(self, wire):
        self.commands.append(json.loads(wire))


class HomeAssistantFeed(unittest.TestCase):
    def test_scope_and_projection(self):
        tv = {**SPEAKER, 'entity_id': 'media_player.tv', 'id': 'tv', 'device_class': 'tv'}
        hidden = {**PLAYER, 'entity_id': 'media_player.hidden', 'id': 'hidden', 'hidden_by': 'user'}
        disabled = {**LIGHT, 'entity_id': 'light.disabled', 'id': 'disabled', 'disabled_by': 'user'}
        sensor = {'id': 'sensor', 'entity_id': 'sensor.private'}
        ws = Socket([LIGHT, tv, hidden, disabled, sensor, PLAYER], {'a': {
            LIGHT['entity_id']: {'s': 'on', 'a': {'brightness': 128, 'rgb_color': [5, 4, 3],
                                              'color_temp_kelvin': 3000, 'color_mode': 'color_temp'}},
            PLAYER['entity_id']: {'s': 'paused', 'a': {'volume_level': 0, 'is_volume_muted': False,
                                                     'media_title': 'Private'}},
            tv['entity_id']: {'s': 'playing'},
        }}, extended={PLAYER['entity_id']: SPEAKER})
        roster, records = next(snapshots(ws, 'test'))
        self.assertEqual([cmd['type'] for cmd in ws.commands], [
            'auth', 'config/area_registry/list', 'config/device_registry/list',
            'config/entity_registry/list', 'config/entity_registry/get_entries', 'subscribe_entities',
        ])
        self.assertEqual(ws.commands[-2]['entity_ids'], [PLAYER['entity_id']])
        self.assertEqual(ws.commands[-1]['entity_ids'], [LIGHT['entity_id'], PLAYER['entity_id']])
        room = 'r' + sha256(b'north').hexdigest()[:12]
        self.assertEqual(roster.room_names, {room: 'Studio'})
        lamp, speaker = roster.devices
        self.assertEqual((lamp['room'], speaker['room']), (room, room))
        self.assertEqual((lamp['name'], speaker['name']), ('Pendant', 'Speaker'))
        self.assertEqual(records, [
            {'id': lamp['id'], 'availability': 'available', 'on': True, 'brightness': 50, 'kelvin': 3000},
            {'id': speaker['id'], 'availability': 'available', 'playback': 'paused', 'volume': 0, 'muted': False},
        ])
        public = json.dumps([roster.devices, records]).lower()
        for private in ('private', 'media_title', 'entry-', 'media_player.', 'light.'):
            self.assertNotIn(private, public)

    def test_deltas_replace_delete_and_remove_without_mutating_prior_snapshots(self):
        entity = LIGHT['entity_id']
        ws = Socket([LIGHT],
                    {'a': {entity: {'s': 'on', 'a': {'brightness': 255, 'rgb_color': [1, 2, 3]}}}},
                    {'c': {entity: {'+': {'a': {'friendly_name': 'Private'}, 'lu': 10}}}},
                    {'c': {entity: {'+': {'a': {'brightness': 0}}, '-': {'a': ['rgb_color']}}}},
                    {'c': {entity: {'+': {'s': 'unavailable'}}}},
                    {'r': [entity]},
                    {'a': {entity: {'s': 'off'}}})
        feed = snapshots(ws, 'test')
        roster, initial = next(feed)
        self.assertTrue(all(timeout is not None for timeout in ws.timeouts))
        key = roster.devices[0]['id']
        self.assertEqual(next(feed)[1], [{'id': key, 'availability': 'available', 'on': True, 'brightness': 0}])
        self.assertEqual(ws.timeouts[-2:], [None, None])
        self.assertEqual(next(feed)[1][0]['availability'], 'unavailable')
        self.assertEqual(next(feed)[1][0]['availability'], 'unknown')
        self.assertEqual(next(feed)[1], [{'id': key, 'availability': 'available', 'on': False, 'brightness': None}])
        self.assertEqual(initial[0]['rgb'], [1, 2, 3])
        self.assertEqual(initial[0]['brightness'], 100)
        with self.assertRaises(ConnectionResetError):
            next(feed)

    def test_audio_readings_are_independent_and_invalid_values_are_not_zero(self):
        entity = PLAYER['entity_id']
        ws = Socket([SPEAKER],
                    {'a': {}},
                    {'a': {entity: {'s': 'playing', 'a': {'volume_level': 0.42, 'is_volume_muted': True}}}},
                    {'c': {entity: {'+': {'s': 'idle'}, '-': {'a': ['is_volume_muted']}}}},
                    {'c': {entity: {'+': {'s': 'buffering', 'a': {'volume_level': False}}}}})
        feed = snapshots(ws, 'test')
        self.assertEqual(next(feed)[1][0]['availability'], 'unknown')
        self.assertIs(next(feed)[1][0]['muted'], True)
        idle = next(feed)[1][0]
        self.assertEqual((idle['playback'], idle['volume'], idle['muted']), ('idle', 42, None))
        invalid = next(feed)[1][0]
        self.assertIsNone(invalid['volume'])
        self.assertIsNone(invalid['playback'])

    def test_reconnect_follows_registry_identity_not_reused_names_or_positions(self):
        roster, _ = next(snapshots(Socket([LIGHT, SPEAKER], {'a': {}}), 'test'))
        renamed = {**LIGHT, 'entity_id': 'light.renamed'}
        replacement = {**LIGHT, 'id': 'replacement'}
        added = {**PLAYER, 'entity_id': 'media_player.new', 'id': 'new'}
        tv = {**SPEAKER, 'device_class': 'tv'}
        ws = Socket([added, tv, replacement, renamed], {'a': {
            LIGHT['entity_id']: {'s': 'off'}, renamed['entity_id']: {'s': 'on'}, PLAYER['entity_id']: {'s': 'playing'},
        }})
        same, (lamp, speaker) = next(snapshots(ws, 'test', roster))
        self.assertIs(same, roster)
        self.assertEqual(ws.commands[-1]['entity_ids'], [renamed['entity_id']])
        self.assertEqual(lamp['id'], roster.devices[0]['id'])
        self.assertIs(lamp['on'], True)
        self.assertEqual(speaker, {'id': roster.devices[1]['id'], 'availability': 'unknown'})
        fresh, _ = next(snapshots(Socket([SPEAKER, renamed], {'a': {}}), 'test'))
        self.assertEqual(fresh.devices[1]['id'], lamp['id'])

    def test_never_subscribe_to_empty_or_ambiguous_scope(self):
        for entries, extended in [
            ([], None),
            ([PLAYER], {PLAYER['entity_id']: {**SPEAKER, 'id': 'different'}}),
            ([PLAYER], {PLAYER['entity_id']: {**SPEAKER, 'hidden_by': 'user'}}),
            ([LIGHT, {**LIGHT, 'entity_id': 'light.other'}], None),
        ]:
            with self.subTest(entries=entries, extended=extended):
                ws = Socket(entries, extended=extended)
                with self.assertRaises(ValueError):
                    next(snapshots(ws, 'test'))
                self.assertNotIn('subscribe_entities', [cmd['type'] for cmd in ws.commands])

    def test_protocol_errors_do_not_echo_private_data(self):
        for reply in [
            {'id': 4, 'type': 'result', 'success': False, 'error': {'message': 'Private'}},
            {'id': 99, 'type': 'event', 'event': {'a': {'Private': {}}}},
            {'id': 4, 'type': 'event', 'event': {'c': {'Private': {}}}},
        ]:
            ws = Socket([LIGHT], {'a': {}})
            ws.replies[-1 if reply['type'] == 'event' else -2] = reply
            with self.assertRaises(ValueError) as error:
                next(snapshots(ws, 'test'))
            self.assertNotIn('Private', str(error.exception))
