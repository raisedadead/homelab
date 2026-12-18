"""Render the read-only client with simulated readings and no network transport."""

import argparse
import base64
import hashlib
import json
import os
import subprocess
from pathlib import Path

from scripts.display_assets import ROOT
from scripts.display_package import load_preview_package
from scripts.display_preview import fixture


def compose(package: Path | None) -> str:
    if package is None:
        config, frames = fixture()
        roster, readings = json.loads(config), json.loads(frames[0])
        plan = (ROOT / 'tests/fixtures/display.svg').read_bytes()
    else:
        roster, plan, readings = load_preview_package(package)

    # Bun gets only the generic client sources. Never run private inputs through a compiler.
    bundle = subprocess.check_output(
        ['bun', 'build', 'display/offline.js', '--target=browser', '--format=iife', '--minify'], cwd=ROOT,
    ).decode()
    css = (ROOT / 'display/view.css').read_text()
    if '</script' in bundle.lower() or '</style' in css.lower():
        raise ValueError('Unsafe inline delimiter')
    digest = base64.b64encode(hashlib.sha256(bundle.encode()).digest()).decode()
    policy = (f"default-src 'none'; script-src 'sha256-{digest}'; style-src 'unsafe-inline'; "
              "img-src data:; connect-src 'none'; base-uri 'none'; form-action 'none'; object-src 'none'")
    image = 'data:image/svg+xml;base64,' + base64.b64encode(plan).decode()
    data = json.dumps({'roster': roster, 'readings': readings, 'plan': image},
                      separators=(',', ':'), allow_nan=False).replace('<', r'\u003c')
    template = (ROOT / 'display/index.html').read_text()
    start = template.index('<link rel="stylesheet"')
    end = template.index('</head>')
    html = (template[:start] + f'<meta http-equiv="Content-Security-Policy" content="{policy}">\n'
            f'<style>{css}</style>\n' + template[end:])
    marker = '<!-- frame-fictional-v1 -->\n' if package is None else ''
    return html.replace('</body>', f'{marker}<script id="fixture" type="application/json">{data}</script>\n'
                        f'<script>{bundle}</script>\n</body>')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--fictional', action='store_true')
    source.add_argument('--preview-package', type=Path)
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
        html = compose(args.preview_package)
        with path.open('x', encoding='utf-8') as output:
            output.write(html)
    except (OSError, ValueError, subprocess.CalledProcessError):
        parser.error('Cannot build preview. Check the package, Bun and unused output path.')


if __name__ == '__main__':
    main()
