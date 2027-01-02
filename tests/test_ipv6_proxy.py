"""Dual-stack tests use temporary files and no host service changes."""
import json
from pathlib import Path
import subprocess
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO/'resource/client/ui-script'


def load(name):
    module = types.ModuleType(name)
    exec(compile((SOURCE/name).read_text(), name, 'exec'), module.__dict__)
    return module


v6 = load('ui-ipv6')
routing = load('service-routing.py')


class IPv6Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root/'state'
        self.smart = self.root/'smart.conf'
        self.smart.write_text('bind :5310\nforce-AAAA-SOA          yes\nserver 1.1.1.1\n')
        (self.root/'vtrui').mkdir()
        self.path = self.root/'vtrui/config.json'
        self.base = json.loads((SOURCE/'ui-NodeOne').read_text().split('config.json\n',1)[1].split('\nEOF',1)[0])
        self.base['outbounds'][0].update(protocol='vless', streamSettings={'sockopt':{'mark':255}})
        self.base['inbounds'].append({'tag':'gwd-forward', 'protocol':'vless'})
        self.path.write_text(json.dumps(self.base))
        self.saved = self.root/'0conf'
        self.saved.write_text(json.dumps({'address':{'udp':'on'}}))
        self.config = {'address':{'ipv6Proxy':'on','udp':'on'},'listB':['example.com'],
                       'listWlan':['10.0.0.5/32', 'fd00::2/128']}
        self.compiler = dict(vars(routing), validate_core=Mock(), proxy_ready=Mock(return_value=True))

    def test_legacy_install_stays_ipv4_and_toggle_is_reversible(self):
        core = v6.render(self.base,self.config)
        self.assertEqual(core,v6.render(core,self.config))
        self.assertEqual(self.base,v6.render(core,{}))
        self.assertEqual([e['listen'] for e in core['inbounds'][-2:]],['::1','::1'])
        self.assertEqual(core['routing']['rules'][-1]['outboundTag'],'direct')
        self.assertEqual(core['routing']['rules'][-3]['source'],['fd00::2/128'])
        self.assertEqual(core['routing']['rules'][-2]['domain'],['domain:example.com'])

    def test_unmarked_outbound_rejected(self):
        self.base['outbounds'][0].pop('streamSettings')
        with self.assertRaises(ValueError):
            v6.render(self.base,self.config)

    def test_cn_set_uses_ipv6_only_and_missing_data_is_rejected(self):
        china = v6.cn_networks(vars(routing),REPO/'resource/rules/geoip.dat')
        self.assertGreater(len(china),100)
        self.assertTrue(all(net.version==6 for net in china))
        with self.assertRaises(ValueError):
            v6.cn_networks(vars(routing),self.root/'missing')

    def test_nft_merging_cannot_hide_missing_or_extra_ipv6_ranges(self):
        expected = [v6.ipaddress.IPv6Network(addr) for addr in
                    ('2400::/33','2400:0:8000::/33','2400:2::/48','2400:3::1/128')]
        elems = [{'range':['2400::','2400:0:ffff:ffff:ffff:ffff:ffff:ffff']},
                 {'prefix':{'addr':'2400:2::','len':48}}, '2400:3::1']
        def actual(items):
            nft = {'nftables':[{'set':{'name':'china','elem':items}}]}
            with patch.object(v6,'run',return_value=Mock(stdout=json.dumps(nft))):
                return v6.live_china()
        self.assertEqual(v6.coverage(expected),actual(elems))
        self.assertNotEqual(v6.coverage(expected),actual(elems[:-1]))
        self.assertNotEqual(v6.coverage(expected),actual(elems+['2400:3::2']))
        with self.assertRaises(ValueError):
            actual([{'unknown': 'bad'}])

    def test_ipv6_diagnostics_detect_changed_geoip_and_stopped_rules(self):
        import hashlib
        path = self.root/'vtrui/geoip.dat'
        path.write_bytes(b'fixture')
        (self.root/'rules').mkdir()
        manifest = {'sources':{'geodata':{'repository':'test','commit':'1'*40}},
                    'updated_at_utc':'today','geodata_updated_at_utc':'yesterday',
                    'files':{'geoip.dat':{'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}}}
        (self.root/'rules/manifest.json').write_text(json.dumps(manifest))
        with patch.object(v6,'live_china') as live, patch.object(v6,'cn_networks',return_value=[]):
            info=v6.rule_info(self.root,self.compiler,False)
            self.assertIsNone(info['synced'])
            self.assertEqual(info['updated'],'yesterday')
            path.write_bytes(b'changed')
            self.assertFalse(v6.rule_info(self.root,self.compiler,True)['synced'])
            live.assert_not_called()

    def test_lan_ownership_and_udp_scope(self):
        args = ('ens1',['2001:db8:1::/64'],['2400:3200::/32'])
        tcp = v6.ruleset({},'tcp',*args)
        self.assertNotIn('flush ruleset',tcp)
        self.assertIn('iifname != "ens1" return',tcp)
        self.assertIn('ip6 saddr != @lan return',tcp)
        self.assertIn('meta mark 255 return',tcp)
        self.assertIn('ct direction reply return',tcp)
        self.assertIn('ip6 daddr @lan return',tcp)
        self.assertNotIn('udp } counter tproxy',tcp)
        self.assertIn('udp } counter tproxy',v6.ruleset({},'tcpudp',*args))

    def test_console_can_pin_both_addresses_before_cn_fallback(self):
        cat = {'services':[{'id':'xbox','devices':True}]}
        policy = {'xbox':{'mode':'default','devices':['2001:db8::2','10.0.0.1']}}
        core = v6.render(self.base,self.config)
        result = routing.compile_routes(self.config,core,cat,policy,{}, {})[0]
        self.assertEqual(result['routing']['rules'][2]['source'],['10.0.0.1','2001:db8::2'])
        self.assertEqual(result['routing']['rules'][-1]['inboundTag'],['gwd6-cn'])
        self.path.write_text(json.dumps(core))
        with patch.object(routing,'validate_core'):
            routing.apply(self.root,cat,self.config,policy,restart=False)
        self.assertEqual((self.root/'IPconsoleSET').read_text(),'add gwdConsole 10.0.0.1\n')
        for invalid in ['::1','fe80::1%lo','ff02::1','::ffff:10.0.0.1']:
            with self.assertRaises(ValueError):
                routing.normalize({'xbox':{'devices':[invalid]}},cat,{})

    def test_smartdns_rejects_duplicate_or_missing_switch(self):
        for text in ['',self.smart.read_text()*2]:
            with self.assertRaises(ValueError):
                v6.smart_config(text,True)

    def test_enable_orders_aaaa_after_rules_and_disable_reverses_it(self):
        events = []
        def restart(unit):
            events.append((unit,'SOA          no' in self.smart.read_text()))
        with patch.object(v6,'run'), patch.object(v6,'plan'), patch.object(v6,'ready',return_value=True), \
             patch.object(v6,'restart',side_effect=restart):
            v6.change(self.root,self.compiler,True,self.state,self.smart)
            self.assertTrue(v6.enabled(v6.read(self.saved)))
            self.assertEqual(events[:3],[('vtrui',False),('iptables-proxy',False),('smartdns',True)])
            events.clear()
            v6.change(self.root,self.compiler,False,self.state,self.smart)
            self.assertEqual(events[0],('smartdns',False))
            self.assertFalse(v6.enabled(v6.read(self.saved)))
            self.assertEqual(v6.read(self.path),self.base)

    def test_missing_route_does_not_modify_files(self):
        before = self.saved.read_bytes()
        with patch.object(v6,'run', return_value=Mock(stdout='[]')), self.assertRaisesRegex(ValueError,'default route'):
            v6.change(self.root,self.compiler,True,self.state,self.smart)
        self.assertEqual(self.saved.read_bytes(),before)
        self.compiler['validate_core'].assert_not_called()

    def test_failed_restart_or_incomplete_rules_restore_original_bytes(self):
        before = {p:p.read_bytes() for p in (self.saved,self.path,self.smart)}
        for failure in ('vtrui','iptables-proxy','smartdns','pihole-FTL','rules'):
            events = []
            def restart(unit):
                events.append(unit)
                if unit == failure and events.count(unit) == 1:
                    raise subprocess.CalledProcessError(1,unit)
            with patch.object(v6,'run'), patch.object(v6,'plan'), patch.object(v6,'ready',return_value=failure!='rules'), \
                 patch.object(v6,'restart',side_effect=restart), self.assertRaisesRegex(ValueError,'restored'):
                v6.change(self.root,self.compiler,True,self.state,self.smart)
            self.assertEqual({p:p.read_bytes() for p in before},before)
            self.assertEqual(events[-5:],['vtrui','iptables-proxy','smartdns','v2dns','pihole-FTL'])

    def test_missing_ipv6_listener_is_not_hidden_by_ipv4(self):
        def run(argv,**opts):
            return subprocess.CompletedProcess(argv,0,stdout=b'LISTEN 0 128 127.0.0.1:9896 0.0.0.0:*')
        with patch.object(routing.subprocess,'run',side_effect=run), patch.object(routing.time,'sleep'):
            self.assertTrue(routing.proxy_ready({}))
            self.assertFalse(routing.proxy_ready(self.config))

    def test_reserved_table_conflict_rejected_before_changes(self):
        with patch.object(v6,'run',side_effect=[Mock(returncode=1),Mock(stdout='[]'),Mock(stdout='[{"table":"226"}]')]) as run:
            with self.assertRaisesRegex(ValueError,'already in use'):
                v6.install(self.state,'')
            self.assertFalse(any('add' in call.args for call in run.call_args_list))
            self.assertFalse(self.state.exists())


if __name__=='__main__':
    unittest.main(verbosity=2)
