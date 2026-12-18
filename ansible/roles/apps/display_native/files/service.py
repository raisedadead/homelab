"""Reconcile boot wiring only. Selection, startup and rollback belong to display_release."""

import fcntl
import json
import os
import pwd
import re
import stat
import subprocess
import sys
from pathlib import Path

if __name__ == '__main__':
    # Use the independently reviewed controller, never the selected release.
    inputs = json.load(sys.stdin)
    controller = Path(sys.argv[1])
    if controller != controller.resolve(strict=True) or controller.is_relative_to(Path(inputs['root']).resolve()):
        raise ValueError('Expected an independent controller')
    sys.path.insert(0, str(controller))

from scripts.display_release import (
    FAILURES,
    NONE,
    ROOT,
    UNIT,
    WEB,
    UserService,
    active,
    digest,
    directory,
    encode,
    preflight,
    read,
    require,
    target,
    write_new,
)


class Manager(UserService):
    @staticmethod
    def linger():
        return subprocess.check_output(
            ['loginctl', 'show-user', str(os.getuid()), '-p', 'Linger', '--value'], timeout=10
        ).strip() == b'yes'

    @staticmethod
    def inspect(unit, state):
        props = 'LoadState,FragmentPath,DropInPaths,UnitFileState,NeedDaemonReload'
        result = subprocess.run(['systemctl', '--user', 'show', '--all', '-p', props, UNIT],
                                capture_output=True, text=True, timeout=10, check=False)
        fields = dict(line.split('=', 1) for line in result.stdout.splitlines())
        require(not fields.get('DropInPaths') and fields.get('NeedDaemonReload') != 'yes')
        if state == 'absent':
            require(fields.get('LoadState') == 'not-found' and not fields.get('FragmentPath'))
        else:
            require(result.returncode == 0 and fields.get('LoadState') == 'loaded'
                    and fields.get('FragmentPath') == str(unit) and fields.get('UnitFileState') == state)

    @staticmethod
    def reload():
        subprocess.run(['systemctl', '--user', 'daemon-reload'], check=True, timeout=15)


def inspect(home, content, manager):
    folder = home / '.config/systemd/user'
    unit = folder / UNIT
    link = folder / 'default.target.wants' / UNIT
    for parent in (home, home / '.config', folder.parent, folder, link.parent):
        if os.path.lexists(parent):
            info = parent.lstat()
            require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o022)
    require(not os.path.lexists(folder / f'{UNIT}.d'))
    state = 'absent'
    if os.path.lexists(unit):
        require(read(unit) == content, 'Refusing to replace an existing unit')
        state = 'disabled'
    if os.path.lexists(link):
        require(state == 'disabled' and link.is_symlink() and os.readlink(link) in (str(unit), f'../{UNIT}'))
        state = 'enabled'
    manager.inspect(unit, state)
    return unit, link, state


def reconcile(spec, home, manager):
    root = Path(spec['root'])
    directory(root)
    require(all(re.fullmatch(r'(/[A-Za-z0-9_.-]+)+', str(path)) for path in (root, ROOT)))
    require(not ROOT.is_relative_to(root) and not root.is_relative_to(ROOT))
    content = spec['unit'].format(root=root, controller=ROOT).encode()
    operation = spec['state']
    desired = {'provision': 'disabled', 'enable': 'enabled', 'disable': 'disabled'}[operation]
    # Share the release controller's lock. A new selection invalidates a reviewed plan.
    with (root / 'target.json').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        unit, link, before = inspect(home, content, manager)
        config = None
        if operation == 'disable':
            # Disabling must still work if the selected release has been damaged.
            require(before != 'absent')
            revision = None
        else:
            args = target(root)
            revision = active(root)
            if operation == 'provision':
                require(revision == NONE and before != 'enabled')
            else:
                require(before != 'absent' and revision != NONE and revision == spec['release'])
                release = root / 'releases' / revision
                require(set(json.loads(read(release / 'release.json'))['web']) == set(WEB))
                require(manager.linger() and manager.running(release), 'Verify linger and the running release first')
                config = preflight(args)
        plan = {'state': operation, 'from': before, 'to': desired, 'unit': digest(content)}
        if revision is not None:
            plan['release'] = revision
        selected = os.readlink(root / 'current') if (root / 'current').is_symlink() else None
        previous_link = os.readlink(link) if before == 'enabled' else None
        approval = digest(encode([spec['host'], spec['helper'], str(unit), os.getuid(), config,
                                  digest(read(root / 'target.json')), selected, previous_link, plan]))
        if not spec['approve']:
            return {**plan, 'changed': False, 'dry_run': True, 'approve': approval}
        require(spec['approve'] == approval, 'Review a fresh boot plan')
        if before != desired:
            if operation == 'provision':
                unit.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                write_new(unit, content)
            elif operation == 'enable':
                link.parent.mkdir(mode=0o700, exist_ok=True)
                link.symlink_to(unit)
            else:
                link.unlink()
            try:
                manager.reload()
                require(inspect(home, content, manager)[2] == desired)
            except (*FAILURES, KeyboardInterrupt):
                if operation == 'provision':
                    unit.unlink()
                elif operation == 'enable':
                    link.unlink()
                elif previous_link is not None:
                    link.symlink_to(previous_link)
                manager.reload()
                raise
        return {**plan, 'changed': before != desired, 'dry_run': False}


if __name__ == '__main__':
    os.umask(0o077)
    require(sys.platform == 'linux' and os.getuid() == os.geteuid() != 0 and ROOT == Path(sys.argv[1]))
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    require(home == home.resolve(strict=True) and home == Path.home())
    print(json.dumps(reconcile(inputs, home, Manager())))
