"""Exact client routes. Neither private data nor fixtures are static assets."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = {
    '/': 'display/index.html',
    **{f'/{name}': f'display/{name}' for name in (
        'view.css', 'view.js', 'pages.js', 'illumination.js', 'symbols.js', 'tones.js',
        'client.js', 'viewer.js', 'feed.js',
    )},
    **{f'/shared/{name}.js': f'shared/{name}.js' for name in ('ui', 'lake', 'light-color', 'snapshots')},
}
TYPES = {'.html': 'text/html', '.css': 'text/css', '.js': 'text/javascript'}


def asset(route: str) -> tuple[str, str] | None:
    relative = FILES.get(route)
    if not relative:
        return None
    path = ROOT / relative
    if path.resolve() != path or not path.is_file():
        return None
    return path.read_text(), TYPES[path.suffix]
