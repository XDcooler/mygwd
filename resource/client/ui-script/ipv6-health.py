#!/usr/bin/python3
"""Check the selected VLESS exit independently of system DNS filtering and routing."""
import concurrent.futures
import copy
import fcntl
import hashlib
import ipaddress
import json
import os
import re
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import time

ROOT = Path('/opt/de_GWD')
CACHE = Path('/run/mygwd6-health.json')
SMART = Path('/etc/smartdns/smartdns.conf')
STATE = Path('/run/mygwd6-state')
ENDPOINTS = {4: ['1.1.1.1', '1.0.0.1'], 6: ['2606:4700:4700::1111', '2606:4700:4700::1001']}


def selected(core):
    outbound, = [o for o in core['outbounds'] if o.get('tag') == 'default' and o.get('protocol') == 'vless']
    if outbound['streamSettings']['sockopt']['mark'] != 255:
        raise ValueError('Invalid outbound mark')
    return outbound


def identity(outbound):
    return hashlib.sha256(json.dumps(outbound, sort_keys=True).encode()).hexdigest()


def probe_config(outbound, ports):
    # Each loopback listener is restricted to a single fixed HTTPS destination.
    # No sniffing, service rules, direct fallback, or browser-supplied targets.
    return {'log': {'loglevel': 'none'}, 'outbounds': [copy.deepcopy(outbound)],
            'inbounds': [{'listen': '127.0.0.1', 'port': port, 'protocol': 'dokodemo-door',
                          'settings': {'address': addr, 'port': 443, 'network': 'tcp'}}
                         for addr, port in ports.items()]}


def trace(version, ports):
    for ip in ENDPOINTS[version]:
        host = '[' + ip + ']' if version == 6 else ip
        result = subprocess.run(['curl', '-q', '--noproxy', '*', '--silent', '--fail', '--globoff',
                                 '--connect-timeout', '3', '--max-time', '5', '--max-filesize', '4096',
                                 '--connect-to', f'{host}:443:127.0.0.1:{ports[ip]}',
                                 'https://' + host + '/cdn-cgi/trace'], capture_output=True, timeout=7)
        if result.returncode:
            continue
        for line in result.stdout.decode(errors='replace').splitlines():
            if line.startswith('ip='):
                try:
                    addr = ipaddress.ip_address(line[3:])
                except ValueError:
                    continue
                if addr.version == version and addr.is_global:
                    return str(addr)
    return None


def probe(root, outbound):
    ports = {}
    handles = []
    try:
        for targets in ENDPOINTS.values():
            for addr in targets:
                sock = socket.socket()
                handles.append(sock)
                sock.bind(('127.0.0.1', 0))
                ports[addr] = sock.getsockname()[1]
        payload = json.dumps(probe_config(outbound, ports)).encode()
    finally:
        for sock in handles:
            sock.close()
    # Feed credentials over an anonymous pipe, never via argv, disk or diagnostic output.
    args = ['setpriv', '--reuid=nobody', '--regid=nogroup', '--clear-groups', '--no-new-privs',
            '--inh-caps=+net_raw', '--ambient-caps=+net_raw', str(root/'vtrui/vtrui'), '-c', 'stdin:']
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, cwd='/') as proc:
        try:
            proc.stdin.write(payload)
            proc.stdin.close()
            for _ in range(50):
                if proc.poll() is not None:
                    raise ValueError('Probe core stopped')
                listing = subprocess.run(['ss', '-H', '-4', '-lntp'], text=True,
                                         capture_output=True, check=True, timeout=3).stdout
                if all(any(f'pid={proc.pid},' in row and f'127.0.0.1:{port}' in row.split()
                           for row in listing.splitlines()) for port in ports.values()):
                    break
                time.sleep(.06)
            else:
                raise ValueError('Probe listeners unavailable')
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                v4, v6 = pool.map(lambda family: trace(family, ports), (4, 6))
            if proc.poll() is not None:
                raise ValueError('Probe interrupted')
            return {'ipv4': v4, 'ipv6': v6}
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()


def domain_block(core, failed_tags, compiler, path):
    names, groups = set(), set()
    for rule in core['routing']['rules']:
        if rule.get('outboundTag') not in failed_tags:
            continue
        for value in rule.get('domain', []):
            kind, _, name = value.partition(':')
            if kind in ('domain','full'):
                names.add(name)
            elif kind == 'geosite':
                groups.add(name.lower())
    if groups:
        for number, wire, raw in compiler['fields'](path.read_bytes()):
            if number != 1 or wire != 2:
                continue
            fields = list(compiler['fields'](raw))
            if not any(k == 1 and w == 2 and val.decode('ascii').lower() in groups for k,w,val in fields):
                continue
            for k, w, entry in fields:
                if k == 2 and w == 2:
                    data = {key: value for key, _, value in compiler['fields'](entry)}
                    if data.get(1) in (2,3) and isinstance(data.get(2),bytes):
                        names.add(data[2].decode('ascii'))
    return sorted(name for name in names if re.fullmatch(r'[A-Za-z0-9_.-]{1,253}',name) and '.' in name)


def dns_mode(active, compiler, v6, path=SMART, domains=()):
    if path.is_symlink():
        raise ValueError('Unexpected DNS path')
    original = path.read_bytes()
    updated = v6['smart_config'](original.decode(), active, domains)
    if updated == original:
        return
    def apply(data):
        compiler['atomic_write'](path, data)
        v6['restart']('smartdns')
        # v2dns is configured with disableCache=true. Flush Pi-hole without restarting FTL.
        v6['run']('systemctl', 'kill', '--kill-whom=main', '--signal=HUP', 'pihole-FTL')
    try:
        apply(updated)
    except Exception:
        apply(original)
        raise


def result_mode(result):
    if result['ipv6']:
        return 'dual' if result['ipv4'] else 'v6only'
    return 'fallback' if result['ipv4'] else 'unreachable'


def evaluate(root, compiler, core):
    outbound = selected(core)
    result = probe(root, outbound)
    result.update(key=identity(outbound), checked=int(time.time()), mode=result_mode(result), pins=[])
    seen = {compiler['outbound_identity'](outbound): result}
    failed = set()
    if result['ipv6']:
        used = {r.get('outboundTag') for r in core['routing']['rules']}
        for out in core['outbounds']:
            tag = out.get('tag', '')
            if not tag.startswith('svc-node-') or tag not in used or out.get('protocol') != 'vless':
                continue
            key = compiler['outbound_identity'](out)
            if not key or out['streamSettings']['sockopt']['mark'] != 255:
                raise ValueError('Unexpected service outbound')
            if key not in seen:
                if len(seen) >= 5:
                    result['limited'] = True
                    break
                seen[key] = probe(root, out)
            if not seen[key]['ipv6']:
                failed.add(tag)
                result['pins'].append({'node':key[0], 'mode':result_mode(seen[key])})
    domains = domain_block(core, failed, compiler, root/'vtrui/geosite.dat') if failed else []
    result['domainCount'] = len(domains)
    return result, domains


def remember(compiler, result):
    compiler['atomic_write'](CACHE, json.dumps(result).encode(), mode=0o600)


def verify(root, compiler, v6, apply=True):
    core = v6['read'](root/'vtrui/config.json')
    result, domains = evaluate(root, compiler, core)
    if apply:
        if core != v6['read'](root/'vtrui/config.json'):
            raise ValueError('Node changed during probe')
        dns_mode(bool(result['ipv6']), compiler, v6, domains=domains)
    remember(compiler, result)
    return result


def snapshot(root, v6, config, outbound):
    report = {'enabled': v6['enabled'](config), 'rules': v6['ready'](STATE),
              'listeners': v6['listeners']('tcpudp' if config['address'].get('udp') == 'on' else 'tcp'),
              'node': outbound['settings']['vnext'][0]['address'],
              'proxy': v6['run']('systemctl', 'is-active', '--quiet', 'iptables-proxy', check=False).returncode == 0,
              'aaaa': v6['aaaa_active'](SMART.read_text())}
    try:
        report['interface'] = v6['network']()[0]
    except (ValueError, subprocess.SubprocessError):
        report['interface'] = None
    try:
        saved = v6['read'](CACHE)
        if saved['key'] == identity(outbound):
            report['limited'] = saved.get('limited', False)
            report.update({k: saved[k] for k in ('ipv4', 'ipv6', 'checked', 'mode', 'pins', 'domainCount')})
    except (OSError, KeyError, ValueError):
        pass
    return report


def automatic():
    # Never hold the web management lock while waiting for Internet probes.
    v6 = runpy.run_path(str(ROOT/'ui-ipv6'))
    compiler = runpy.run_path(str(ROOT/'service-routing.py'))
    config = v6['read'](ROOT/'0conf')
    if not v6['enabled'](config):
        return
    core = v6['read'](ROOT/'vtrui/config.json')
    outbound = selected(core)
    if not snapshot(ROOT, v6, config, outbound)['proxy']:
        return
    result, domains = evaluate(ROOT, compiler, core)
    directory = Path('/var/lib/de-gwd-panel')
    directory.mkdir(mode=0o700, exist_ok=True)
    with (directory/'management.lock').open('a') as panel, compiler['deployment_lock'](ROOT):
        fcntl.flock(panel, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if config != v6['read'](ROOT/'0conf') or core != v6['read'](ROOT/'vtrui/config.json'):
            return
        report = snapshot(ROOT, v6, config, outbound)
        if not report['proxy'] or report.get('checked', 0) >= result['checked']:
            return
        ready = all(report[k] for k in ('interface','rules','listeners'))
        dns_mode(ready and bool(result['ipv6']), compiler, v6, domains=domains)
        remember(compiler, result)


def main(action):
    v6 = runpy.run_path(str(ROOT/'ui-ipv6'))
    compiler = runpy.run_path(str(ROOT/'service-routing.py'))
    with compiler['deployment_lock'](ROOT):
        config = v6['read'](ROOT/'0conf')
        outbound = selected(v6['read'](ROOT/'vtrui/config.json'))
        report = snapshot(ROOT, v6, config, outbound)
        if action in ('on', 'off'):
            if not report['proxy']:
                raise ValueError('Start the proxy first')
            if action == 'on' and not report['interface']:
                raise ValueError('No LAN IPv6')
            v6['change'](ROOT, compiler, action == 'on', STATE)
        elif action == 'check':
            if report['proxy'] and report['enabled'] and not all(report[k] for k in ('interface','rules','listeners')):
                dns_mode(False, compiler, v6)
            verify(ROOT, compiler, v6, all(report[k] for k in ('enabled','proxy','interface','rules','listeners')))
        report = snapshot(ROOT, v6, v6['read'](ROOT/'0conf'), outbound)
        try:
            report['geoip'] = v6['rule_info'](ROOT, compiler, report['rules'])
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
            report['geoip'] = None
        print(json.dumps(report))


if __name__ == '__main__':
    if os.geteuid() or len(sys.argv) != 2 or sys.argv[1] not in ('status','check','on','off','auto'):
        sys.exit(2)
    try:
        directory = Path('/var/lib/de-gwd-update')
        directory.mkdir(mode=0o700, exist_ok=True)
        with (directory/'update.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            if sys.argv[1] == 'auto':
                automatic()
            else:
                main(sys.argv[1])
    except BlockingIOError:
        sys.exit(0 if sys.argv[1]=='auto' else 1)
    except Exception as exc:
        sys.exit('IPv6 diagnostics failed (' + type(exc).__name__ + ')')
