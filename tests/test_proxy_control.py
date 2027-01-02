"""Regression tests for applied proxy state, DNS transitions and failure recovery."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import types
import unittest
from unittest.mock import patch, call

driver = types.ModuleType('proxy_control')
source = Path(__file__).resolve().parents[1] / 'resource/client/ui-script/proxy-control.py'
exec(compile(source.read_bytes(), str(source), 'exec'), driver.__dict__)


class ProxyControl(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.enterContext(patch.object(driver, 'ROOT', root))
        (root/'0conf').write_text(json.dumps({'address': {'udp': 'on'}}))
        (root/'vtrui').mkdir()
        self.core = root/'vtrui/config.json'
        self.core.write_text(json.dumps({'inbounds': [
            {'protocol': 'dokodemo-door', 'listen': '127.0.0.1', 'port': 9896}]}))
        self.run = self.enterContext(patch.object(driver, 'run'))
        self.run.return_value.stdout = 'listener'
        self.unit = self.enterContext(patch.object(driver, 'unit', return_value='active'))
        self.upstream = self.enterContext(patch.object(driver, 'upstream', return_value=[driver.SPLIT]))
        self.rules = self.enterContext(patch.object(driver, 'interception', return_value=(True, True, True)))

    def test_on_requires_rules_listeners_and_dns(self):
        self.assertEqual(driver.status(), {'state': 'on', 'udp': True})
        self.run.return_value.stdout = ''
        self.assertEqual(driver.status()['state'], 'partial')
        self.run.return_value.stdout = 'listener'
        self.rules.return_value = True, True, False
        self.assertEqual(driver.status()['state'], 'partial')
        self.rules.return_value = True, True, True
        self.upstream.return_value = [driver.DIRECT]
        self.assertEqual(driver.status()['state'], 'partial')

    def test_off_requires_no_interception_and_direct_dns(self):
        self.unit.side_effect = lambda name: 'inactive' if name == driver.UNIT else 'active'
        self.assertEqual(driver.status()['state'], 'partial')
        self.upstream.return_value = [driver.DIRECT]
        self.assertEqual(driver.status()['state'], 'partial')
        self.rules.return_value = False, False, False
        self.assertEqual(driver.switch(False), {'state': 'off', 'udp': False})
        self.run.assert_not_called()

    def test_dns_waits_for_new_socket_without_duplicate_restart(self):
        self.upstream.side_effect = [[driver.SPLIT], [driver.DIRECT]]
        self.run.return_value.returncode = 0
        self.run.return_value.stdout = '127.0.0.1'
        with patch.object(driver, 'dns_sockets', side_effect=[{1}, {1}, {2}]), patch.object(driver.time, 'sleep') as sleep:
            driver.set_dns([driver.DIRECT])
        sleep.assert_called_once()
        self.run.assert_any_call(str(driver.ROOT/'ui-piholeConfig'), 'upstream', driver.DIRECT, '--no-restart')
        self.assertFalse(any(args.args[0] == 'systemctl' for args in self.run.mock_calls))

    def test_stop_clears_stale_rules_and_old_connections(self):
        with patch.object(driver, 'status', side_effect=[{'state':'on'}, {'state':'off'}]), patch.object(driver, 'set_dns') as dns:
            driver.switch(False)
        dns.assert_called_once_with([driver.DIRECT])
        self.run.assert_has_calls([call('systemctl', 'stop', driver.UNIT),
                                   call(str(driver.ROOT/'ui-proxyRules'), 'down'),
                                   call('systemctl', 'restart', 'vtrui')])

    def test_shared_inbounds_survive_stop(self):
        self.core.write_text('{"inbounds":[{"protocol":"vless"}]}')
        self.rules.return_value = False, False, False
        with patch.object(driver, 'status', side_effect=[{'state':'on'}, {'state':'off'}]), patch.object(driver, 'set_dns'):
            driver.switch(False)
        self.run.assert_called_once_with('systemctl', 'stop', driver.UNIT)

    def test_restart_confirms_split_dns(self):
        with patch.object(driver, 'status', side_effect=[{'state':'off'}, {'state':'on'}]), patch.object(driver, 'set_dns') as dns:
            driver.switch(True)
        dns.assert_called_once_with([driver.SPLIT])
        self.run.assert_any_call('systemctl', 'restart', driver.UNIT, timeout=40)

    def test_unconfirmed_stop_restores_active_rules_and_dns(self):
        with patch.object(driver, 'status', side_effect=[{'state':'on'}, {'state':'partial'}]), patch.object(driver, 'set_dns') as dns:
            with self.assertRaises(RuntimeError):
                driver.switch(False)
        self.run.assert_any_call('systemctl', 'restart', driver.UNIT, timeout=40)
        self.assertEqual(dns.call_args_list, [call([driver.DIRECT]), call([driver.SPLIT])])


if __name__ == '__main__':
    unittest.main()
