#!/usr/bin/env python3
"""Control transparent interception independently of saved node selection."""
import fcntl
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import time
import tomllib

ROOT = Path('/opt/de_GWD')
DNS = Path('/etc/pihole/pihole.toml')
DIRECT = '127.0.0.1#5310'
SPLIT = '127.0.0.1#5350'
UNIT = 'iptables-proxy'


def run(*args, check=True, timeout=25):
    return subprocess.run(args, text=True, capture_output=True, check=check, timeout=timeout)


def unit(name):
    return run('systemctl', 'show', name, '--property=ActiveState', '--value').stdout.strip()


def upstream():
    return tomllib.loads(DNS.read_text())['dns']['upstreams']


def interception():
    rules = run('iptables', '-w', '3', '-t', 'mangle', '-S').stdout.splitlines()
    hooks = ('-A PREROUTING -j DE_GWD_PREROUTING', '-A OUTPUT -j DE_GWD_OUTPUT')
    attached = any(line.startswith(('-A PREROUTING ', '-A OUTPUT ')) and
                   any('-j ' + name in line for name in ('DE_GWD_', 'V2PROXY', 'TPROXY --on-port 9896'))
                   for line in rules)
    def transport(proto):
        return (f'-A DE_GWD_OUTPUT -p {proto} -j V2PROXY' in rules and
                any(line.startswith(f'-A DE_GWD_PREROUTING -p {proto} ') and
                    '-j TPROXY ' in line and '--on-port 9896 ' in line for line in rules))
    policy = any(str(row.get('table')) == '220' and row.get('fwmark') == '0x9'
                 and row.get('priority') == 100 for row in json.loads(run('ip','-j','-4','rule').stdout))
    route = any(str(row.get('table')) == '220' and row.get('type') == 'local'
                and row.get('dev') == 'lo' and row.get('dst') == 'default'
                for row in json.loads(run('ip','-j','-4','route','show','table','all').stdout))
    return (attached or policy or route, all(h in rules for h in hooks) and policy and route
            and transport('tcp'), transport('udp'))


def status():
    address = json.loads((ROOT/'0conf').read_text())['address']
    present, tcp, udp = interception()
    dual = address.get('ipv6Proxy') == 'on'
    ipv6 = Path('/run/mygwd6-state')
    v6_present = ipv6.exists()
    v6_ok = not dual and not v6_present
    if dual or v6_present:
        helper = runpy.run_path(str(ROOT/'ui-ipv6'))
        installed = helper['installed']()
        v6_present = v6_present or bool(installed)
        v6_ok = dual and installed == {'nft', 'route', 'rule'} and helper['listeners'](
            'tcpudp' if address.get('udp') == 'on' else 'tcp')
    state, dns = unit(UNIT), upstream()
    healthy = unit('pihole-FTL') == 'active' and unit('smartdns') == 'active'
    if (healthy and state == 'inactive' and not present and not v6_present and dns == [DIRECT]):
        return {'state':'off', 'udp':False}
    if (healthy and state == 'active' and tcp and v6_ok and dns == [SPLIT]
            and run('ss', '-H', '-4', '-lnt', '( sport = :9896 )').stdout.strip()
            and (not udp or run('ss', '-H', '-4', '-lnu', '( sport = :9896 )').stdout.strip())
            and udp == (address.get('udp') == 'on')
            and unit('vtrui') == 'active' and unit('v2dns') == 'active'):
        return {'state':'on', 'udp':udp}
    return {'state':'partial', 'udp':False}


def dns_sockets():
    output = run('ss', '-H', '-4', '-ulne', '( sport = :53 )').stdout
    return set(re.findall(r'\bino:(\d+)', output))


def set_dns(servers):
    changed = upstream() != servers
    previous = dns_sockets()
    if changed:
        # Pi-hole 6 watches pihole.toml and restarts itself on upstream changes.
        # A concurrent systemctl restart can hang until TimeoutStopSec.
        run(str(ROOT/'ui-piholeConfig'), 'upstream', *servers, '--no-restart')
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        current = dns_sockets()
        if (current and (not changed or current.isdisjoint(previous))
                and unit('pihole-FTL') == 'active' and upstream() == servers):
            probe = run('dig', '@127.0.0.1', '+time=1', '+tries=1', '+short', 'pi.hole', 'A', check=False)
            if probe.returncode == 0 and probe.stdout.strip():
                return
        time.sleep(.2)
    raise RuntimeError('DNS reload not confirmed')


def switch(enabled):
    before = status()
    if not enabled and before['state'] == 'off':
        return before
    old_dns = upstream()
    old_active = unit(UNIT) == 'active'
    target = 'on' if enabled else 'off'
    try:
        if enabled:
            run('systemctl', 'restart', 'v2dns', 'vtrui')
            run('systemctl', 'restart', UNIT, timeout=40)
            set_dns([SPLIT])
        else:
            set_dns([DIRECT])
            run('systemctl', 'stop', UNIT)
            if interception()[0] or Path('/run/mygwd6-state').exists():
                run(str(ROOT/'ui-proxyRules'), 'down')
            # Close old sessions without terminating a shared forwarding service.
            inbounds = json.loads((ROOT/'vtrui/config.json').read_text())['inbounds']
            if inbounds and all(i.get('protocol') == 'dokodemo-door' and
                                i.get('listen') in ('127.0.0.1', '::1') and
                                i.get('port') in (9896,9897) for i in inbounds):
                run('systemctl', 'restart', 'vtrui')
        after = status()
        if after['state'] != target:
            raise RuntimeError('Transparent proxy state not confirmed')
        return after
    except Exception:
        for restore in (lambda: run('systemctl', 'restart' if old_active else 'stop', UNIT, timeout=40),
                        lambda: set_dns(old_dns)):
            try:
                restore()
            except Exception:
                print('Proxy recovery incomplete', file=sys.stderr)
        raise


def main():
    if os.geteuid() != 0 or sys.argv[1:] not in (['status'], ['stop'], ['restart']):
        sys.exit(2)
    if sys.argv[1] == 'status':
        result = status()
    else:
        # Share the deployment lock with the service and rule compilers.
        directory = os.open(ROOT, os.O_RDONLY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with (ROOT/'.proxy-config.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                result = switch(sys.argv[1] == 'restart')
        finally:
            os.close(directory)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
