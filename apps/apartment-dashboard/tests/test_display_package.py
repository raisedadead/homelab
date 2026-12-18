import json
import subprocess
import sys
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from scripts.display_author import Conflict, open_layout, save_layout
from scripts.display_package import (
    build_package,
    default_preferences,
    load_live_package,
    load_package,
    load_preview_package,
)

PLAN = b'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 200">
  <defs><linearGradient id="oak"><stop stop-color="#fed"/></linearGradient></defs>
  <g style="--trim:#aaa"><rect width="20" height="40" fill="url(#oak)" stroke="var(--trim)"/></g>
</svg>'''


def digest(data):
    return sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n').encode()


def save(path, value):
    path.write_bytes(value)
    path.chmod(0o600)


class DisplayPackageTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.output = self.root / 'release'
        self.source = {
            'version': 1, 'mode': 'preview', 'plan_sha256': digest(PLAN), 'bindings': [],
            'rooms': [{'id': 'a', 'name': 'Atrium'}, {'id': 'b', 'name': 'Studio'}],
            'devices': [
                {'id': 'arc', 'name': 'Arc', 'room': 'a', 'audio': False},
                {'id': 'disc', 'name': 'Arc', 'room': 'b', 'audio': False},
                {'id': 'radio', 'name': 'Radio', 'room': 'b', 'audio': True},
            ],
            'pins': [{'id': 'arc', 'x': 0.1, 'y': 0.7}],
        }
        self.prefs = default_preferences(self.source)

    def test_preferences_follow_stable_identity_across_upgrade_and_restore(self):
        move = {'id': 'arc', 'x': 0.3, 'y': 0.2}
        self.prefs.update(rooms=[{'id': 'b'}], devices=[{'id': 'disc', 'name': 'Desk'}], pins=[move])
        saved = encode(self.prefs)
        first = build_package(self.source, PLAN, self.prefs, self.output)
        self.assertEqual((first['unplaced'], first['unverified']), (1, 3))
        original, art, readings = load_preview_package(self.output)
        self.assertEqual(art, PLAN)
        self.assertEqual([r['id'] for r in readings], ['disc', 'arc', 'radio'])
        self.assertIsInstance(readings[0]['on'], bool)
        self.assertIn('volume', readings[-1])
        with self.assertRaises(ValueError):
            load_live_package(self.output)
        upgrade = self.root / 'upgrade'
        newer = json.loads(encode(self.source))
        newer['rooms'].append({'id': 'c', 'name': 'Deck'})
        newer['devices'][0]['name'] = 'Renamed'
        newer['devices'].reverse()
        newer['devices'].append({'id': 'new', 'name': 'Arc', 'room': 'c', 'audio': False})
        second = build_package(newer, PLAN, self.prefs, upgrade)
        self.assertNotEqual(first['revision'], second['revision'])
        roster, _ = load_package(upgrade)
        self.assertEqual([r['id'] for r in roster['rooms']], ['b', 'a', 'c'])
        self.assertEqual([d['name'] for d in roster['devices']], ['Desk', 'Radio', 'Renamed', 'Arc'])
        self.assertEqual(roster['plan']['pins'], [move])
        restored = self.root / 'restored'
        result = build_package(self.source, PLAN, json.loads(saved), restored)
        self.assertEqual(result['revision'], first['revision'])
        self.assertEqual(load_package(restored), (original, PLAN))
        self.assertEqual(encode(self.prefs), saved)

    def test_focus_and_spill_follow_room_keys_not_pin_order(self):
        region = [[[0, 0], [0.5, 0], [0.5, 1], [0, 1]]]
        layers = {'regions': {'a': region}, 'spill': {}}
        self.source['layers'] = layers
        self.prefs.update(rooms=[{'id': 'b'}], pins=[{'id': 'arc', 'x': .4, 'y': .8}])
        build_package(self.source, PLAN, self.prefs, self.output)
        roster, art, _ = load_preview_package(self.output)
        self.assertEqual(roster['plan'], {'layers': layers, 'pins': self.prefs['pins']})
        self.assertEqual(art, PLAN)
        for invalid in ({'b': region}, {'a': [[[0, 0], [1, 1], [0, 1.5]]]},
                        {'a': [[[0, 0], [1, 0], [True, 1]]]}, {'a': []}):
            layers['spill'] = invalid
            with self.assertRaises(ValueError):
                build_package(self.source, PLAN, self.prefs, self.root / 'rejected')

    def test_presentation_icons_follow_identity_and_cannot_reclassify_devices(self):
        self.prefs.update(rooms=[{'id': 'b', 'name': 'Studio space', 'icon': 'desk'}],
                          devices=[{'id': 'disc', 'icon': 'wall'}])
        build_package(self.source, PLAN, self.prefs, self.output)
        roster, _ = load_package(self.output)
        self.assertEqual(roster['rooms'][0], self.prefs['rooms'][0])
        self.assertEqual(roster['devices'][0]['icon'], 'wall')
        self.assertNotIn('icon', roster['devices'][1])
        for key, icon in [('radio', 'bulb'), ('disc', 'speaker'), ('arc', 'bed'), ('arc', '<svg>')]:
            self.prefs['devices'] = [{'id': key, 'icon': icon}]
            with self.assertRaises(ValueError):
                build_package(self.source, PLAN, self.prefs, self.root / 'invalid')

    def test_invalid_ambiguous_and_removed_marks_keep_list_entries(self):
        for index, mark in enumerate([{'id': 'arc', 'x': 0.3, 'y': 0.4},
                                      {'id': 'disc', 'x': 0.1, 'y': 0.7}]):
            source = self.source | {'pins': self.source['pins'] + [mark]}
            dest = self.root / str(index)
            result = build_package(source, PLAN, self.prefs, dest)
            self.assertEqual(result['ambiguous'], index + 1)
            roster, _ = load_package(dest)
            self.assertEqual(roster['plan']['pins'], [])
            self.assertEqual(roster['devices'], self.source['devices'])
        self.source['pins'].append({'id': 'disc', 'x': -1})
        self.prefs['pins'] = [{'id': 'arc'}]
        result = build_package(self.source, PLAN, self.prefs, self.output)
        self.assertEqual((result['ambiguous'], result['unplaced']), (1, 1))
        self.assertEqual(load_package(self.output)[0]['plan']['pins'], [])

    def test_replacement_does_not_inherit_preferences_or_bindings(self):
        self.source['devices'][0]['id'] = 'replacement'
        self.source['pins'] = []
        self.prefs.update(devices=[{'id': 'arc', 'name': 'Foyer'}], pins=[{'id': 'arc', 'x': 0, 'y': 0}])
        build_package(self.source, PLAN, self.prefs, self.output)
        roster, _ = load_package(self.output)
        self.assertEqual(roster['devices'][0]['name'], 'Arc')
        self.assertEqual(roster['plan']['pins'], [])

    def test_invalid_identity_edits_and_mixed_revisions_fail_before_publish(self):
        device = self.source['devices'][0]
        for change in [{'version': True}, {'plan_sha256': '0' * 64}, {'devices': [device, device]},
                       {'devices': [device | {'room': 'unknown'}]}, {'bindings': [{'id': 'arc'}]}]:
            with self.assertRaises(ValueError):
                build_package(self.source | change, PLAN, self.prefs, self.output)
        for edit in [{'pins': [{'id': 'arc', 'x': True, 'y': 0.1}]}, {'pins': self.source['pins'] * 2},
                     {'mode': 'live'}, {'plan_sha256': '0' * 64}, {'rooms': [{'id': 'a', 'name': ' '}]}]:
            with self.assertRaises(ValueError):
                build_package(self.source, PLAN, self.prefs | edit, self.output)
        self.assertFalse(self.output.exists())

    def test_live_author_rejects_stale_invalid_and_unsafe_replacements(self):
        identity = 'fictional-stable-entry'
        key = 'd' + digest(identity.encode())[:12]
        source = self.source | {
            'mode': 'live', 'devices': [self.source['devices'][0] | {'id': key}], 'pins': [],
            'bindings': [{'id': key, 'registry_id': identity, 'verified': True}],
        }
        prefs = default_preferences(source)
        source_file, plan, path = (self.root / name for name in ('source.json', 'plan.svg', 'preferences.json'))
        save(source_file, encode(source))
        save(plan, PLAN)
        save(path, encode(prefs))
        session = open_layout(self.root)
        self.assertNotIn(identity.encode(), encode(session))
        self.assertNotIn(b'bindings', encode(session))
        base = session['revision']
        for edit in [
            {'mode': 'preview'}, {'bindings': []}, {'rooms': [{'id': 'a', 'name': chr(0x202E)}]},
            {'devices': [{'id': key, 'room': 'b'}]}, {'devices': [{'id': key, 'icon': 'speaker'}]},
            {'devices': [{'id': key, 'on': True}]}, {'devices': [{'id': 'other'}]},
            {'pins': [{'id': key, 'x': 1.1, 'y': .1}]}, {'pins': [{'id': 'other'}]},
        ]:
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                save_layout(self.root, base, prefs | edit)
            self.assertEqual(path.read_bytes(), encode(prefs))

        draft = prefs | {'devices': [{'id': key, 'icon': 'wall', 'name': 'Gallery'}]}
        for target in (plan, source_file):
            original = target.read_bytes()
            save(target, original + b' ')
            with self.assertRaises(Conflict):
                save_layout(self.root, base, draft)
            self.assertEqual(path.read_bytes(), encode(prefs))
            save(target, original)

        with path.open('rb') as previous:
            save_layout(self.root, base, draft)
            self.assertEqual(previous.read(), encode(prefs))
        with self.assertRaises(Conflict):
            save_layout(self.root, base, prefs)
        self.assertEqual(path.read_bytes(), encode(draft))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        updated = open_layout(self.root)
        self.assertEqual(updated['current']['devices'][0]['icon'], 'wall')
        save(self.root / 'manifest.json', b'{}')
        with self.assertRaises(ValueError):
            save_layout(self.root, updated['revision'], prefs)
        self.assertEqual(path.read_bytes(), encode(draft))

    def test_live_requires_verified_registry_hash_and_no_preview_payload(self):
        identity = 'fictional-stable-entry'
        key = 'd' + digest(identity.encode())[:12]
        device = self.source['devices'][0] | {'id': key}
        binding = {'id': key, 'registry_id': identity, 'verified': True}
        live = self.source | {'mode': 'live', 'devices': [device], 'pins': [], 'bindings': [binding]}
        prefs = default_preferences(live)
        for bad in [[], [binding | {'verified': False}], [binding | {'registry_id': 'other'}], [binding] * 2]:
            with self.assertRaises(ValueError):
                build_package(live | {'bindings': bad}, PLAN, prefs, self.output)
        build_package(live, PLAN, prefs, self.output)
        roster, _ = load_live_package(self.output)
        self.assertEqual(roster['devices'], [device])
        for file in self.output.iterdir():
            self.assertNotIn(identity.encode(), file.read_bytes())
        with self.assertRaises(ValueError):
            load_preview_package(self.output)
        save(self.output / 'readings.json', b'[]')
        with self.assertRaises(ValueError):
            load_live_package(self.output)
        (self.output / 'readings.json').unlink()
        # A package produced by a broken packager can have internally consistent
        # checksums and still bind the wrong registry entry.
        path = self.output / 'bindings.json'
        entries = json.loads(path.read_bytes())
        entries[0]['registry_sha256'] = '0' * 64
        save(path, encode(entries))
        self.reseal(path)
        with self.assertRaises(ValueError):
            load_live_package(self.output)

    def reseal(self, path):
        index = path.parent / 'manifest.json'
        manifest = json.loads(index.read_bytes())
        manifest['files'][path.name] = digest(path.read_bytes())
        del manifest['revision']
        manifest['revision'] = digest(encode(manifest))
        save(index, encode(manifest))

    def test_reject_active_or_remote_art_even_with_matching_digest(self):
        for content in [b'<script>run()</script>', b'<rect onclick="run()"/>', b'<foreignObject/>',
                        b'<use href="//example.org/p.svg#x"/>', b'<use href="data:text/html,abc"/>',
                        b'<rect fill="url(&#x68;ttps://example.org/x)"/>', b'<style>@import "x"</style>',
                        b'<g style="--trim:#abc;fill:url(//example.org/x)"/>', b'<animate/>',
                        b'<g xml:base="https://example.org"><use href="#local"/></g>']:
            plan = PLAN.replace(b'</svg>', content + b'</svg>')
            source = self.source | {'plan_sha256': digest(plan)}
            with self.subTest(element=content), self.assertRaises(ValueError):
                build_package(source, plan, default_preferences(source), self.output)
        build_package(self.source, PLAN, self.prefs, self.output)
        path = self.output / 'plan.svg'
        save(path, b'<?xml-stylesheet href="https://example.org/x"?>' + PLAN)
        self.reseal(path)
        with self.assertRaises(ValueError):
            load_package(self.output)

    def test_new_private_destination_and_intact_regular_files_required(self):
        link = self.root / 'linked'
        link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            build_package(self.source, PLAN, self.prefs, link / 'other')
        build_package(self.source, PLAN, self.prefs, self.output)
        with self.assertRaises(FileExistsError):
            build_package(self.source, PLAN, self.prefs, self.output)
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o700)
        for path in self.output.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        plan = self.output / 'plan.svg'
        save(plan, PLAN + b' ')
        with self.assertRaises(ValueError):
            load_package(self.output)
        plan.unlink()
        save(self.root / 'copy', PLAN)
        plan.symlink_to(self.root / 'copy')
        with self.assertRaises((ValueError, OSError)):
            load_package(self.output)

    def test_cli_never_reseeds_or_prints_private_content(self):
        def cli(*args):
            return subprocess.run([sys.executable, '-B', '-m', 'scripts.display_package', *args],
                                  cwd=Path(__file__).resolve().parents[1], text=True, capture_output=True, check=False)

        source, plan, prefs = (self.root / name for name in ('source.json', 'drawing.svg', 'prefs.json'))
        save(source, encode(self.source))
        save(plan, PLAN)
        cli('init', source, prefs).check_returncode()
        private = 'Private display alias'
        edited = self.prefs | {'rooms': [{'id': 'a', 'name': private}]}
        save(prefs, encode(edited))
        self.assertNotEqual(cli('init', source, prefs).returncode, 0)
        build = cli('build', source, plan, prefs, self.output)
        build.check_returncode()
        status = cli('status', self.output)
        status.check_returncode()
        self.assertEqual(load_package(self.output)[0]['rooms'][0]['name'], private)
        self.assertEqual(json.loads(status.stdout)['revision'], json.loads(build.stdout)['revision'])
        self.assertNotIn(private, status.stdout + status.stderr + build.stdout + build.stderr)
