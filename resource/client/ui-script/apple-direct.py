#!/usr/bin/env python3
"""Apply the Apple DNS preference without relying on a server array index."""
import argparse
import copy
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path('/opt/de_GWD')
APPLE_DOMAINS = ('geosite:apple', 'geosite:apple-cn',
                 'domain:icloud.com', 'domain:icloud-content.com')


def updated(config, core, enabled):
    config, core = copy.deepcopy(config), copy.deepcopy(core)
    if not isinstance(config, dict) or not isinstance(config.get('dns', {}), dict):
        raise ValueError('Invalid saved DNS settings')
    dns = core.get('dns') if isinstance(core, dict) else None
    servers = dns.get('servers') if isinstance(dns, dict) else None
    if not isinstance(servers, list):
        raise ValueError('Invalid DNS server configuration')
    direct = []
    # Preserve explicit user whitelist entries even when they overlap this switch.
    whitelist = config.get('listW') or []
    if not isinstance(whitelist, (list, dict)):
        raise ValueError('Invalid direct domain list')
    keep = {'domain:' + name for name in whitelist if isinstance(name, str)}
    for server in servers:
        if not isinstance(server, dict):
            continue
        domains = server.get('domains', [])
        if not isinstance(domains, list) or not all(isinstance(value, str) for value in domains):
            raise ValueError('Invalid DNS domain rules')
        if 'domains' in server:
            # Also remove rules left at a wrong index by older helper versions.
            server['domains'] = [value for value in domains if value not in APPLE_DOMAINS or value in keep]
        if (server.get('address') in ('127.0.0.1', 'localhost')
                and server.get('port') == 5310 and not server.get('expectIPs')):
            direct.append(server)
    if enabled:
        if len(direct) != 1:
            raise ValueError('Cannot identify a unique domestic DNS server')
        domains = direct[0].setdefault('domains', [])
        domains.extend(value for value in APPLE_DOMAINS if value not in domains)
        config.setdefault('dns', {})['APPLEdir'] = 'on'
    else:
        config.setdefault('dns', {}).pop('APPLEdir', None)
    return config, core


def atomic(path, content):
    if path.is_symlink():
        raise ValueError('Refusing a symbolic-link DNS configuration')
    descriptor, temporary = tempfile.mkstemp(prefix='.' + path.name + '.', dir=path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, 'wb') as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def apply(root, enabled, restart=False, runner=subprocess.run):
    root = Path(root)
    descriptor = os.open(root, os.O_RDONLY)
    try:
        # Share the service-routing/rule-update deployment lock.
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        paths = (root/'0conf', root/'v2dns/config.json')
        if any(path.is_symlink() for path in paths):
            raise ValueError('Refusing a symbolic-link DNS configuration')
        before = {path: path.read_bytes() for path in paths}
        config, core = updated(json.loads(before[paths[0]]), json.loads(before[paths[1]]), enabled)
        after = {path: (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode()
                 for path, value in zip(paths, (config, core))}

        def reload():
            runner(['systemctl', 'restart', 'v2dns'], check=True, timeout=45,
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            runner(['systemctl', 'is-active', '--quiet', 'v2dns'], check=True, timeout=5,
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        written, restarted = [], False
        try:
            # Commit runtime rules before publishing the saved switch state.
            for path in reversed(paths):
                if after[path] != before[path]:
                    atomic(path, after[path])
                    written.append(path)
            if restart:
                restarted = True
                reload()
        except Exception:
            recovery_errors = []
            for path in reversed(written):
                try:
                    atomic(path, before[path])
                except Exception as error:
                    recovery_errors.append(error)
            if restarted:
                try:
                    reload()
                except Exception as error:
                    recovery_errors.append(error)
            if recovery_errors:
                raise RuntimeError('Apple DNS update failed; recovery was incomplete') from None
            raise
        return {'appleDirect': config.get('dns', {}).get('APPLEdir') == 'on'}
    finally:
        os.close(descriptor)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('enable', 'disable'))
    parser.add_argument('--restart', action='store_true')
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error('Changing Apple DNS requires root')
    try:
        print(json.dumps(apply(ROOT, args.operation == 'enable', args.restart)))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print('Apple DNS change failed: ' + str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
