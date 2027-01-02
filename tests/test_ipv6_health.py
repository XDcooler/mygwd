"""Use fixed fixtures instead of remote nodes or system services."""
import copy
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

HELPERS = Path(__file__).resolve().parents[1]/'resource/client/ui-script'


def load(name):
    module = types.ModuleType(name)
    exec(compile((HELPERS/name).read_text(), name, 'exec'), module.__dict__)
    return module


health = load('ipv6-health.py')
routing = load('service-routing.py')
v6 = load('ui-ipv6')
panel = load('ui-panel')
DUAL = dict(ipv4='1.2.3.4', ipv6='2606:4700::1')
SINGLE = dict(ipv4='1.2.3.4', ipv6=None)


class HealthTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.smart = self.root/'smart.conf'
        self.smart.write_text('force-AAAA-SOA          no\nserver 127.0.0.1\n')
        node = {'domain':'node.example','path':'/private','uuid':'11111111-1111-4111-8111-111111111111'}
        self.out = routing.make_outbound(node, 'default')
        self.pin = routing.make_outbound(dict(node,domain='other.example'), 'svc-node-abc')
        self.core = {'outbounds':[self.out,self.pin],
                     'routing':{'rules':[{'outboundTag':'svc-node-abc','domain':['domain:video.example']}]}}
        self.v6 = dict(vars(v6), restart=Mock(), run=Mock())

    def test_fallback_and_recovery_do_not_change_routes(self):
        before = copy.deepcopy(self.core)
        for probe,mode in [(SINGLE,'fallback'),(DUAL,'dual')]:
            with patch.object(health,'probe',side_effect=lambda *_:probe.copy()):
                result,domains = health.evaluate(self.root,vars(routing),self.core)
            self.assertEqual(result['mode'],mode)
            health.dns_mode(bool(result['ipv6']),vars(routing),self.v6,self.smart,domains)
            self.assertEqual(v6.aaaa_active(self.smart.read_text()),mode=='dual')
            self.assertEqual(self.core,before)
        self.assertEqual(self.v6['restart'].call_count,2)
        self.assertNotIn('private',json.dumps(result))

    def test_both_failed_does_not_claim_ipv4_success(self):
        self.assertEqual(health.result_mode({'ipv4':None,'ipv6':None}),'unreachable')

    def test_only_pinned_domains_are_suppressed_then_restored(self):
        with patch.object(health,'probe',side_effect=[DUAL.copy(),SINGLE.copy()]):
            result,domains = health.evaluate(self.root,vars(routing),self.core)
        self.assertEqual(result['pins'],[{'node':'other.example','mode':'fallback'}])
        self.assertEqual(domains,['video.example'])
        original = self.smart.read_text()
        for _ in range(2):
            health.dns_mode(True,vars(routing),self.v6,self.smart,domains)
        self.assertIn('address /video.example/#6',self.smart.read_text())
        self.assertTrue(v6.aaaa_active(self.smart.read_text()))
        self.v6['restart'].assert_called_once_with('smartdns')
        health.dns_mode(True,vars(routing),self.v6,self.smart)
        self.assertEqual(self.smart.read_text(),original)

    def test_failed_dns_reload_restores_content(self):
        original = self.smart.read_bytes()
        self.v6['restart'].side_effect=[OSError(),None]
        with self.assertRaises(OSError):
            health.dns_mode(False,vars(routing),self.v6,self.smart)
        self.assertEqual(self.smart.read_bytes(),original)

    def test_probe_has_only_fixed_loopback_inbounds_and_no_direct_outbound(self):
        core=health.probe_config(self.out,{'2606:4700:4700::1111':42001})
        self.assertEqual(core['outbounds'],[self.out])
        self.assertEqual(core['inbounds'][0]['listen'],'127.0.0.1')
        self.assertNotIn('sniffing',core['inbounds'][0])
        self.assertEqual(core['inbounds'][0]['settings']['port'],443)

    def test_forged_target_or_mode_rejected(self):
        with patch.object(panel,'run',return_value='{}') as run:
            for params in ({'mode':'shell'}, {'mode':'on','host':'other'}, {'mode':[]}, {}):
                with self.assertRaises(panel.Rejected):
                    panel.perform('ipv6',params,{})
            run.assert_not_called()
            panel.perform('ipv6',{'mode':'check'}, {})
            self.assertEqual(run.call_args.args[0][-1], 'check')

    def test_untrusted_dns_rule_cannot_inject_config(self):
        with self.assertRaises(ValueError):
            v6.smart_config(self.smart.read_text(),True,['bad.test/\nserver 127.0.0.1'])


if __name__ == '__main__':
    unittest.main()
