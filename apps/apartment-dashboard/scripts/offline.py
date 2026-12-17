"""Package a private illustrated layout and minimal control snapshot for offline review."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def illustration(plan, rooms):
    # Only explicit name matches establish an area. Unmatched controls still work.
    aliases = {label.casefold(): key for key, label in rooms.items()}
    for space in plan['spaces']:
        matches = {aliases[name.casefold()] for name in space.pop('labels', []) if name.casefold() in aliases}
        if len(matches) == 1:
            space['room'] = matches.pop()
    return plan


def page(data, bundle, *, monitor_port=None):
    preview = ROOT / 'preview'
    template = (preview / 'apartment.html').read_text()
    css = (preview / 'apartment.css').read_text()
    if '</script' in bundle.lower():
        raise ValueError('Unsafe script delimiter in JS build')
    digest = base64.b64encode(hashlib.sha256(bundle.encode()).digest()).decode()
    connect = "'none'" if monitor_port is None else f'ws://127.0.0.1:{monitor_port:d}'
    policy = (f"default-src 'none'; script-src 'sha256-{digest}'; style-src 'unsafe-inline'; "
              f"img-src data:; connect-src {connect}; base-uri 'none'; form-action 'none'; object-src 'none'")
    snapshot = json.dumps(data, allow_nan=False, separators=(',', ':')).replace('<', r'\u003c')
    template = template.replace('<meta charset="utf-8">', '<meta charset="utf-8">\n'
                                f'  <meta http-equiv="Content-Security-Policy" content="{policy}">')
    template = template.replace('<link rel="stylesheet" href="./apartment.css">', f'<style>{css}</style>')
    template = template.replace('<script type="module" src="./apartment.js"></script>', '')
    return template.replace('</body>', f'<script type="application/json" id="snapshot">{snapshot}</script>\n'
                            f'<script type="module">{bundle}</script>\n</body>')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('work', type=Path)
    args = parser.parse_args()
    work = args.work.resolve(strict=True)
    if work.is_relative_to(ROOT.parents[1]) or work.stat().st_mode & 0o077:
        parser.error('Use a private directory outside the checkout (mode 0700)')
    os.umask(0o077)
    data = json.loads((work / 'inventory.json').read_text())
    drawing = (work / 'illustration.json').read_bytes()
    data['drawing'] = hashlib.sha256(drawing).hexdigest()
    data['plan'] = illustration(json.loads(drawing), data['roomNames'])
    html = page(data, (work / 'personal.js').read_text())
    temp = work / 'dashboard.tmp'
    with temp.open('x') as out:
        out.write(html)
    temp.replace(work / 'dashboard.html')


if __name__ == '__main__':
    main()
