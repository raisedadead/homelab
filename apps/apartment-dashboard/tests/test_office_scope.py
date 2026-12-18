import json
import stat
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from scripts.display_package import (
    build_package,
    default_preferences,
    load_live_package,
)
from scripts.office_scope import write_scope


class OfficeScopeTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.package = self.root / 'release'
        self.output = self.root / 'office.json'
        plan = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"/>'
        source: dict = {
            'version': 1, 'mode': 'live', 'plan_sha256': sha256(plan).hexdigest(),
            'rooms': [{'id': 'a', 'name': 'Gallery'}, {'id': 'b', 'name': 'Loft'},
                      {'id': 'c', 'name': 'Deck'}, {'id': 'd', 'name': 'Loft'}],
            'devices': [], 'bindings': [], 'pins': [],
        }
        for room, identity in [('a', 'arc'), ('a', 'disc'), ('b', 'other')]:
            key = 'd' + sha256(identity.encode()).hexdigest()[:12]
            source['devices'].append({'id': key, 'name': 'Lamp', 'room': room, 'audio': False})
            source['bindings'].append({'id': key, 'registry_id': identity, 'verified': True})
        source['pins'].append({'id': source['devices'][0]['id'], 'x': 0.4, 'y': 0.2})
        prefs = default_preferences(source)
        prefs['rooms'] = [{'id': 'a', 'name': 'Studio'}]
        self.revision = build_package(source, plan, prefs, self.package)['revision']

    def test_uses_reviewed_label_and_counts_list_only_lights_without_repackaging(self):
        digest = sha256(b'music').hexdigest()
        counts = write_scope(self.package, self.revision, 'Studio', 'floor_2', self.output, digest, 'Audio')
        self.assertEqual(counts, {'lights': 2, 'speakers': 1})
        self.assertEqual(stat.S_IMODE(self.output.stat().st_mode), 0o600)
        self.assertEqual(json.loads(self.output.read_bytes()), {
            'room': 'a', 'area': 'floor_2', 'speaker': {'registry_sha256': digest, 'name': 'Audio'},
        })
        with self.assertRaises(FileExistsError):
            write_scope(self.package, self.revision, 'Studio', 'elsewhere', self.output)
        with self.assertRaises(ValueError):
            write_scope(self.package, self.revision, 'Studio', 'floor_2', self.package / 'policy')
        roster, _ = load_live_package(self.package, revision=self.revision)
        self.assertEqual([item['room'] for item in roster['devices']], ['a', 'a', 'b'])

    def test_requires_unique_exact_nonempty_selection_and_reviewed_revision(self):
        for room in ('Loft', 'Deck', 'Gallery', 'studio', ''):
            with self.subTest(room=room), self.assertRaises(ValueError):
                write_scope(self.package, self.revision, room, 'floor_2', self.output)
        with self.assertRaises(ValueError):
            write_scope(self.package, '0' * 64, 'Studio', 'floor_2', self.output)
        with self.assertRaises(ValueError):
            write_scope(self.package, self.revision, 'Studio', ' ', self.output)
        self.assertFalse(self.output.exists())

    def test_rejects_partial_or_colliding_speaker_and_unsafe_destination(self):
        other = sha256(b'other').hexdigest()
        for digest, name in [(other, 'HiFi'), (other[:12] + 'a' * 52, 'HiFi'), ('Z' * 64, 'HiFi'),
                             ('0' * 64, 'a\nb'), ('0' * 64, None), (None, 'HiFi')]:
            with self.assertRaises(ValueError):
                write_scope(self.package, self.revision, 'Studio', 'floor_2', self.output, digest, name)
        public = self.root / 'public'
        public.mkdir()
        public.chmod(0o755)
        with self.assertRaises(ValueError):
            write_scope(self.package, self.revision, 'Studio', 'floor_2', public / 'policy')
        link = self.root / 'link'
        link.symlink_to(self.output)
        with self.assertRaises(FileExistsError):
            write_scope(self.package, self.revision, 'Studio', 'floor_2', link)
        self.assertFalse(self.output.exists())
        write_scope(self.package, self.revision, 'Studio', 'floor_2', self.output)
        self.assertEqual(json.loads(self.output.read_bytes()), {'room': 'a', 'area': 'floor_2'})
