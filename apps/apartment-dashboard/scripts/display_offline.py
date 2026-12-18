"""Render the display with simulated readings and no network transport."""

import argparse
import base64
import hashlib
import json
import os
import subprocess
from pathlib import Path

from scripts.display_assets import ROOT
from scripts.display_package import (
    _decode,
    _fields,
    _private,
    _read,
    load_preview_package,
)
from scripts.display_preview import fixture


def compose(package: Path | None, *, interactive=False, profiles: Path | None = None) -> str:
    if package is None:
        config, frames = fixture()
        roster, readings = json.loads(config), json.loads(frames[0])
        plan = (ROOT / 'tests/fixtures/display.svg').read_bytes()
        if interactive:
            # The synthetic HA feed uses live-shaped IDs. Preview preferences
            # must belong to the disjoint preview namespace, even in a demo.
            for records in (roster['devices'], roster['plan']['pins'], readings):
                for record in records:
                    record['id'] = 'preview-' + record['id']
    else:
        roster, plan, readings = load_preview_package(package)

    if profiles is not None:
        if not interactive or package is None:
            raise ValueError('Profiles require a private interactive preview')
        _private(profiles.parent)
        capabilities = _decode(_read(profiles))
        _fields(capabilities, *(d['id'] for d in roster['devices'] if not d['audio']))
        for profile in capabilities.values():
            _fields(profile, 'brightness', 'white', 'color')
            if not all(type(flag) is bool for flag in profile.values()):
                raise ValueError('Invalid preview capabilities')
    elif interactive and package is not None:
        raise ValueError('Private review requires explicit simulated capabilities')
    else:
        capabilities = None

    # Compile separate entry points. The passive file never ships a command adapter.
    entry = 'display/review.js' if interactive else 'display/offline.js'
    bundle = subprocess.check_output(
        ['bun', 'build', entry, '--target=browser', '--format=iife', '--minify'], cwd=ROOT,
    ).decode()
    css = (ROOT / 'display/view.css').read_text()
    if interactive:
        css += (ROOT / 'display/light-controls.css').read_text()
        css += (ROOT / 'display/review.css').read_text()
        css += (ROOT / 'display/editor.css').read_text()
        css += (ROOT / 'display/frame-preview.css').read_text()
    if '</script' in bundle.lower() or '</style' in css.lower():
        raise ValueError('Unsafe inline delimiter')
    digest = base64.b64encode(hashlib.sha256(bundle.encode()).digest()).decode()
    policy = (f"default-src 'none'; script-src 'sha256-{digest}'; style-src 'unsafe-inline'; "
              "img-src data:; connect-src 'none'; base-uri 'none'; form-action 'none'; object-src 'none'")
    image = 'data:image/svg+xml;base64,' + base64.b64encode(plan).decode()
    payload = {'roster': roster, 'readings': readings, 'plan': image, 'profiles': capabilities}
    if interactive:
        art = hashlib.sha256(plan).hexdigest()
        scope = hashlib.sha256(json.dumps([art, roster], sort_keys=True).encode()).hexdigest()
        payload['layout'] = {'digest': art, 'scope': scope}
    data = json.dumps(payload, separators=(',', ':'), allow_nan=False).replace('<', r'\u003c')
    template = (ROOT / 'display/index.html').read_text()
    start = template.index('<link rel="stylesheet"')
    end = template.index('</head>')
    html = (template[:start] + f'<meta http-equiv="Content-Security-Policy" content="{policy}">\n'
            f'<style>{css}</style>\n' + template[end:])
    marker = '<!-- frame-fictional-v1 -->\n' if package is None and not interactive else ''
    return html.replace('</body>', f'{marker}<script id="fixture" type="application/json">{data}</script>\n'
                        f'<script>{bundle}</script>\n</body>')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--fictional', action='store_true')
    source.add_argument('--preview-package', type=Path)
    parser.add_argument('--interactive', action='store_true', help='Enable in-memory simulated lighting controls')
    parser.add_argument('--profiles', type=Path, help='Private capability profiles for the interactive review')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        path = args.output
        if args.preview_package:
            folder = path.parent.resolve(strict=True)
            if (folder.is_relative_to(ROOT.parents[1]) or folder.stat().st_mode & 0o077
                    or folder.stat().st_uid != os.getuid() or folder.is_relative_to(args.preview_package.resolve())):
                parser.error('Use a separate private output directory outside the checkout')
        html = compose(args.preview_package, interactive=args.interactive, profiles=args.profiles)
        with path.open('x', encoding='utf-8') as output:
            output.write(html)
    except (OSError, ValueError, subprocess.CalledProcessError):
        parser.error('Cannot build preview. Check the package, Bun and unused output path.')


if __name__ == '__main__':
    main()
