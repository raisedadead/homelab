import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from scripts.display_access import Access
from scripts.display_commands import (
    APPROVAL_MS,
    FRESH_MS,
    RATE,
    REQUEST_MS,
    CommandPolicy,
    Light,
)

ORIGIN = 'https://display.example'
POWER = frozenset({'on'})
FULL = POWER | {'brightness', 'kelvin', 'rgb'}


def binding(name, **overrides) -> dict:
    digest = sha256(name.encode()).hexdigest()
    return {'id': 'd' + digest[:12], 'verified': True, 'audio': False, 'registry_sha256': digest,
            'registry_id': name, 'entity_id': 'light.' + name, **overrides}


class CommandTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.now = 1_800_000_000_000
        clock = patch('time.time', side_effect=lambda: self.now / 1000)
        clock.start()
        self.addCleanup(clock.stop)
        self.access = Access(Path(directory.name) / 'access.db')
        self.access.bind('a' * 64)
        self.desk = self.pair('desk')
        self.phone = self.pair('phone')
        self.color = Light(**binding('prism'), brightness=True, kelvin=(2400, 6000), rgb=True)
        self.binary = Light(**binding('switch'))
        self.policy = CommandPolicy(self.access, ORIGIN, [self.color, self.binary])
        self.scope = {self.color.id: FULL, self.binary.id: POWER}
        self.policy.approve(self.desk, self.scope, self.now + APPROVAL_MS)
        self.serial = 0
        self.observe(1)
        self.observe(1, id=self.binary.id)

    def pair(self, viewer, lifetime=600):
        secret = self.access.redeem(self.access.issue(viewer, lifetime))
        assert secret is not None
        return secret

    def observe(self, revision, **fields):
        row = {'id': self.color.id, 'availability': 'available', 'on': False} | fields
        self.policy.observe(row, revision, self.now)

    def request(self, **fields):
        self.serial += 1
        return {'requestId': f'command-{self.serial}', 'id': self.color.id, 'revision': 1,
                'expires': self.now + REQUEST_MS, 'change': {'on': True}} | fields

    def refuse(self, request, expected, session=None, origin=ORIGIN):
        self.assertEqual(self.policy.submit(origin, session or self.desk, request), (expected, None))

    def accept(self, request, session=None):
        status, call = self.policy.submit(ORIGIN, session or self.desk, request)
        self.assertEqual(status, 'pending')
        assert call is not None
        return call

    def result(self, request, session=None):
        return self.policy.status(ORIGIN, session or self.desk, request['requestId'])

    def test_no_guessed_binding_ambiguous_target_or_overbroad_grant(self):
        for invalid in ({'audio': True}, {'verified': 1}, {'registry_id': 'replaced'}, {'id': 'preview'},
                        {'entity_id': 'media_player.other'}, {'entity_id': 'light.all'},
                        {'entity_id': 'light.one,light.two'}, {'kelvin': (6000, 2400)}, {'brightness': 1}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                Light(**binding('candidate', **invalid))
        alias = Light(**binding('alias', entity_id=self.color.entity_id))
        with self.assertRaises(ValueError):
            CommandPolicy(self.access, ORIGIN, [self.color, alias])
        with self.assertRaises(ValueError):
            CommandPolicy(self.access, 'http://display.example', [self.color])
        for scopes in ({self.binary.id: FULL}, {'other': POWER}, {self.color.id: frozenset({'rgb'})},
                       {self.color.id: POWER | {'toggle'}}):
            with self.assertRaises(ValueError):
                self.policy.approve(self.phone, scopes, self.now + REQUEST_MS)
        self.refuse(self.request(), 'denied', self.phone)

    def test_grant_is_separate_from_pairing_and_bound_to_one_session_origin_and_target(self):
        for origin in ('', 'null', ORIGIN + '/', ORIGIN + '.example'):
            self.refuse(self.request(), 'denied', origin=origin)
        self.refuse(self.request(), 'denied', 'not-a-session')
        self.refuse(self.request(), 'denied', self.phone)
        self.policy.approve(self.phone, {self.color.id: POWER}, self.now + REQUEST_MS)
        self.refuse(self.request(id=self.binary.id), 'denied', self.phone)
        self.refuse(self.request(change={'brightness': 1}), 'denied', self.phone)
        self.refuse(self.request(change={'brightness': 1}, id=self.binary.id), 'denied')
        replacement = self.pair('phone')
        self.refuse(self.request(), 'denied', self.phone)
        self.refuse(self.request(), 'denied', replacement)
        self.scope.clear()
        self.accept(self.request())
        self.access.bind('b' * 64)
        self.refuse(self.request(id=self.binary.id), 'denied')

    def test_wire_envelope_is_not_a_service_or_area_selector(self):
        for extra in ({'area_id': 'kitchen'}, {'service': 'toggle'}, {'entity_id': 'light.other'}):
            self.refuse(self.request(**extra), 'invalid')
        for token in (True, '', 'bad id', 'a' * 65):
            self.refuse(self.request(requestId=token), 'invalid')
        for target in ('light.prism', 'all', [self.color.id], 'unapproved'):
            self.refuse(self.request(id=target), 'denied')
        self.refuse(self.request(change={'toggle': True}), 'denied')
        self.refuse(self.request(change={'on': True, 'rgb': [0, 0, 0]}), 'invalid')
        self.refuse(self.request(change={}), 'invalid')
        self.refuse(self.request(revision=True), 'stale')
        self.refuse(self.request(expires=True), 'expired')

    def test_strict_light_argument_types_and_device_limits(self):
        for key, values in [('on', [1, 'on']), ('brightness', [False, 0, 101, 1.5]),
                            ('kelvin', [2399, 6001, 3000.0]),
                            ('rgb', [[0, 0], [256, 0, 0], [1, 0, -1], [True, 1, 1], [1, 2, 3, 4]])]:
            for value in values:
                with self.subTest(key=key, value=value):
                    self.refuse(self.request(change={key: value}), 'invalid')

    def test_explicit_service_arguments_and_authoritative_feedback_only(self):
        for revision, (change, data) in enumerate([
            ({'on': True}, {}), ({'on': False}, {}),
            ({'brightness': 1}, {'brightness_pct': 1}), ({'brightness': 100}, {'brightness_pct': 100}),
            ({'kelvin': 2400}, {'color_temp_kelvin': 2400}), ({'kelvin': 6000}, {'color_temp_kelvin': 6000}),
            ({'rgb': [0, 128, 255]}, {'rgb_color': [0, 128, 255]}),
        ], 1):
            request = self.request(change=change, revision=revision)
            call = self.accept(request)
            self.assertEqual(call.entity_id, self.color.entity_id)
            self.assertEqual(call.service, 'light.turn_off' if change.get('on') is False else 'light.turn_on')
            if 'rgb' in change:
                request['change']['rgb'][0] = 99
                change = {'rgb': [0, 128, 255]}
            self.assertEqual(call.data, data)
            self.assertNotIn(call.entity_id, repr(call))
            self.observe(revision, **change)
            self.assertEqual(self.result(request), 'pending')
            self.observe(revision + 1, **({'on': True} | change))
            self.assertEqual(self.result(request), 'confirmed')
            self.refuse(request, 'duplicate')

    def test_two_clients_reconcile_external_state_and_do_not_share_results(self):
        self.policy.approve(self.phone, self.scope, self.now + APPROVAL_MS)
        first = self.request(change={'brightness': 1})
        call = self.accept(first)
        self.refuse(first, 'duplicate')
        self.refuse(self.request(), 'busy', self.phone)
        self.assertEqual(self.result(first, self.phone), 'denied')
        self.observe(2, id=self.binary.id, on=True)
        self.assertEqual(self.result(first), 'pending')
        self.observe(2, on=False, brightness=1)
        self.assertEqual(self.result(first), 'contradicted')
        self.refuse(self.request(), 'stale', self.phone)
        second = self.request(revision=2)
        self.accept(second, self.phone)
        self.policy.deny(call)
        self.observe(3, on=True)
        self.assertEqual(self.result(second, self.phone), 'confirmed')
        self.assertEqual(self.result(first), 'contradicted')
        self.refuse(self.request(revision=2), 'stale')

    def test_in_flight_or_partial_observations_cannot_confirm_a_setting(self):
        earlier = self.now
        self.now += 1000
        request = self.request(change={'brightness': 1})
        self.accept(request)
        event = {'id': self.color.id, 'availability': 'available', 'on': True, 'brightness': 1}
        self.policy.observe(event, 2, earlier)
        self.assertEqual(self.result(request), 'pending')
        del event['on']
        self.policy.observe(event, 3, self.now)
        self.assertEqual(self.result(request), 'unavailable')
        self.observe(4, on=True)
        another = self.request(change={'brightness': 1}, revision=4)
        self.accept(another)
        self.observe(5, on=True, brightness=True)
        self.assertEqual(self.result(another), 'contradicted')

    def test_loss_timeout_unavailability_and_denial_never_requeue(self):
        first = self.request()
        self.accept(first)
        earlier = self.now
        self.now += 1000
        self.policy.disconnect()
        self.assertEqual(self.result(first), 'offline')
        blocked = self.request()
        self.refuse(blocked, 'offline')
        self.observe(1)
        self.policy.observe({'id': self.color.id, 'availability': 'available', 'on': True}, 2, earlier)
        self.refuse(self.request(revision=2), 'offline')
        self.observe(2, on=True)
        self.refuse(blocked | {'revision': 2}, 'duplicate')
        self.assertEqual(self.result(first), 'offline')
        second = self.request(revision=2)
        self.accept(second)
        self.now += REQUEST_MS
        self.observe(3, on=True)
        self.assertEqual(self.result(second), 'timeout')
        third = self.request(revision=3)
        self.policy.deny(self.accept(third))
        self.assertEqual(self.result(third), 'denied')
        self.refuse(self.request(revision=3), 'stale')
        self.observe(4, availability='unavailable')
        self.refuse(self.request(revision=4), 'unavailable')
        self.observe(5)
        fourth = self.request(revision=5)
        self.accept(fourth)
        self.observe(6, availability='unknown')
        self.assertEqual(self.result(fourth), 'unavailable')

    def test_reading_age_expiry_and_revocation_are_independent(self):
        for deadline in (self.now, self.now + REQUEST_MS + 1):
            self.refuse(self.request(expires=deadline), 'expired')
        self.now += FRESH_MS
        self.observe(1)
        self.refuse(self.request(), 'stale')
        self.observe(2)
        self.policy.approve(self.phone, self.scope, self.now + 1000)
        self.refuse(self.request(revision=2), 'expired', self.phone)
        self.now += 1000
        self.refuse(self.request(revision=2), 'denied', self.phone)
        pending = self.request(revision=2)
        self.accept(pending)
        self.policy.revoke('desk')
        self.observe(3, on=True)
        self.assertEqual(self.result(pending), 'denied')
        self.refuse(self.request(revision=3), 'denied')
        self.policy.approve(self.desk, self.scope, self.now + REQUEST_MS)
        self.refuse(pending, 'duplicate')
        self.access.revoke('desk')
        self.refuse(self.request(revision=3), 'denied')
        brief = self.pair('brief', lifetime=1)
        self.policy.approve(brief, self.scope, self.now + REQUEST_MS)
        self.now += 1000
        self.refuse(self.request(revision=3), 'denied', brief)

    def test_session_rate_cannot_starve_another_viewer(self):
        self.policy.approve(self.phone, self.scope, self.now + APPROVAL_MS)
        for _ in range(RATE):
            self.refuse(self.request(revision=0), 'stale')
        limited = self.request()
        self.refuse(limited, 'rate')
        self.assertEqual(self.result(limited), 'rate')
        self.accept(self.request(id=self.binary.id), self.phone)
        self.now += 1000
        self.refuse(limited, 'duplicate')
        self.accept(self.request())
