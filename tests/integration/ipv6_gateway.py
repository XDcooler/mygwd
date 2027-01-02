"""Root Linux integration test. All addressing and firewall changes stay inside unshare."""
from pathlib import Path
import json
import os
import runpy
import shutil
import subprocess as sp
import sys
import tempfile
import time
import uuid

BASE = Path(__file__).resolve().parents[2]
SOURCE = BASE/'resource/client/ui-script'
CORE = Path('/opt/de_GWD/vtrui/vtrui')


def cmd(*args, **options):
    return sp.run(args, check=True, **options)


def main(root):
    for name in ('ui-ipv6', 'service-routing.py', 'ui-proxyRules'):
        shutil.copy2(SOURCE/name, root/name)
    runtime = root/'run'
    runtime.mkdir()
    (root/'systemctl').write_text('#!/bin/sh\n[ "$1" = is-active ]\n')
    (root/'systemctl').chmod(0o755)
    os.environ.update(DE_GWD_ROOT=str(root), DE_GWD_RUN_DIRECTORY=str(runtime),
                      PATH=str(root)+':'+os.environ['PATH'])
    (root/'vtrui').mkdir()
    (root/'vtrui/geoip.dat').symlink_to(CORE.parent/'geoip.dat')
    (root/'chnrouteSET').write_text('add chnroute 1.0.1.0/24\n')
    config = {'address': {'ipv6Proxy': 'on', 'udp': 'on'}}
    (root/'0conf').write_text(json.dumps(config))
    tool = runpy.run_path(str(root/'ui-ipv6'))
    cmd('ip', 'link', 'set', 'lo', 'up')
    cmd('ip', 'link', 'add', 'lan', 'type', 'veth', 'peer', 'name', 'pc')
    cmd('ip', 'link', 'set', 'lan', 'up')
    cmd('ip', 'addr', 'add', '10.1.0.1/24', 'dev', 'lan')
    cmd('ip', 'route', 'add', 'default', 'dev', 'lan')
    cmd('ip', '-6', 'addr', 'add', '2001:db8:1::1/64', 'dev', 'lan', 'nodad')
    cmd('ip', '-6', 'route', 'add', 'default', 'dev', 'lan')
    pc = sp.Popen(['unshare', '-n', 'sleep', '70'])
    processes = [pc]
    try:
        for _ in range(100):
            if os.readlink(f'/proc/{pc.pid}/ns/net') != os.readlink('/proc/self/ns/net'):
                break
            time.sleep(.02)
        cmd('ip', 'link', 'set', 'pc', 'netns', str(pc.pid))
        ns = ['nsenter', '-t', str(pc.pid), '-n']
        cmd(*ns, 'ip', 'link', 'set', 'pc', 'up')
        cmd(*ns, 'ip', '-6', 'addr', 'add', '2001:db8:1::2/64', 'dev', 'pc', 'nodad')
        cmd(*ns, 'ip', '-6', 'route', 'add', 'default', 'via', '2001:db8:1::1')
        # The LAN has no way to reach the test IPs. Only a TPROXY connection
        # can return a response. Map the two exits to distinct local echo ports.
        echo = """
import socket, threading, time
def serve(port,kind,tag):
    s=socket.socket(socket.AF_INET6,kind)
    s.bind(('::1',port))
    if kind==socket.SOCK_STREAM: s.listen()
    while True:
        if kind==socket.SOCK_STREAM:
            c,_=s.accept()
            with c: c.sendall(tag+c.recv(1024))
        else:
            data,peer=s.recvfrom(1024)
            s.sendto(tag+data,peer)
for port,tag in [(18100,b'node'),(18101,b'direct')]:
    for kind in (socket.SOCK_STREAM,socket.SOCK_DGRAM):
        threading.Thread(target=serve,args=(port,kind,tag),daemon=True).start()
time.sleep(70)
"""
        processes.append(sp.Popen([sys.executable, '-c', echo]))
        def exit_config(tag, port):
            return {'tag': tag, 'protocol': 'freedom', 'settings': {'redirect': '[::1]:'+str(port)},
                    'streamSettings': {'sockopt': {'mark': 255}}}
        identity = str(uuid.uuid4())
        server = {'inbounds': [{'protocol':'vless','listen':'127.0.0.1','port':18099,
                   'settings':{'clients':[{'id':identity}], 'decryption':'none'}}],
                  'outbounds':[exit_config('remote',18100)]}
        base = json.loads((SOURCE/'ui-NodeOne').read_text().split('config.json\n',1)[1].split('\nEOF',1)[0])
        base.pop('dns')
        base['routing']['rules'] = []
        base['outbounds'] = [{'protocol':'vless','tag':'default','settings':{'vnext':[{
            'address':'127.0.0.1','port':18099,'users':[{'id':identity,'encryption':'none'}]}]},
            'streamSettings':{'sockopt':{'mark':255}}},exit_config('direct',18101)]
        client = tool['render'](base, config)
        for name, core in [('server',server),('client',client)]:
            path = root/(name+'.json')
            path.write_text(json.dumps(core))
            processes.append(sp.Popen([CORE,'-c',path]))
        time.sleep(.6)
        cmd('nft', 'add', 'table', 'ip6', 'unrelated')
        cmd('bash', root/'ui-proxyRules', 'up', 'tcpudp')
        assert tool['ready'](runtime/'mygwd6-state')
        compiler = runpy.run_path(str(root/'service-routing.py'))
        expected = tool['cn_networks'](compiler, root/'vtrui/geoip.dat')
        assert tool['coverage'](expected) == tool['live_china']()
        print('PASS: live IPv6 CN coverage matches GeoIP')
        probe = """
import socket,sys
for target,tag in [('2606:4700::1234',b'node'),('2400:3200::1',b'direct')]:
    for kind in (socket.SOCK_STREAM,socket.SOCK_DGRAM):
        with socket.socket(socket.AF_INET6,kind) as sock:
            sock.settimeout(3)
            sock.connect((target,18443))
            sock.sendall(b'ping')
            actual = sock.recv(100)
            assert actual == tag+b'ping', actual
            print(sys.argv[1],target,kind.name,actual,flush=True)
"""
        cmd(*ns, sys.executable, '-c', probe, 'LAN')
        cmd(sys.executable, '-c', probe, 'local')
        # A device exception must override both geographic defaults.
        processes[-1].terminate()
        processes[-1].wait(timeout=5)
        config['listWlan'] = ['2001:db8:1::2/128']
        path.write_text(json.dumps(tool['render'](client, config)))
        processes.append(sp.Popen([CORE, '-c', path]))
        time.sleep(.6)
        cmd(*ns, sys.executable, '-c', probe.replace("b'node'", "b'direct'"), 'LAN exception')
        cmd('bash', root/'ui-proxyRules', 'up', 'tcp')
        assert b'udp' not in sp.check_output(['nft','list','chain','ip6','mygwd6','proxy'])
        cmd('nft','delete','table','ip6','mygwd6')
        cmd('bash', root/'ui-proxyRules', 'down')
        cmd('bash', root/'ui-proxyRules', 'down')
        assert not (runtime/'mygwd6-state').exists()
        assert b'mygwd6' not in sp.check_output(['nft','list','tables'])
        assert b'lookup 226' not in sp.check_output(['ip','-6','rule'])
        assert b'unrelated' in sp.check_output(['nft','list','tables'])
        cmd('ip', '-6', 'rule', 'add', 'pref', '106', 'lookup', 'main')
        attempt = sp.run(['bash', root/'ui-proxyRules', 'up', 'tcp'], capture_output=True)
        assert attempt.returncode and b'conflict' in attempt.stderr
        assert b'106:' in sp.check_output(['ip','-6','rule'])
        assert b'DE_GWD_PREROUTING' in sp.check_output(['iptables','-t','mangle','-S'])
        print('PASS: TCP-only mode, cleanup, routing conflict and IPv4 preservation')
    finally:
        for p in reversed(processes):
            p.terminate()
            p.wait(timeout=5)


if __name__ == '__main__':
    if len(sys.argv) == 1:
        os.execvp('unshare', ['unshare','-n',sys.executable,__file__,os.readlink('/proc/self/ns/net')])
    interfaces = json.loads(sp.check_output(['ip', '-j', 'link']))
    if sys.argv[1] == os.readlink('/proc/self/ns/net') or [r['ifname'] for r in interfaces] != ['lo']:
        sys.exit('Requires a new empty network namespace')
    with tempfile.TemporaryDirectory() as folder:
        main(Path(folder))
