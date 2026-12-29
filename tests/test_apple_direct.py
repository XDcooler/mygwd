"""Apple DNS changes use private files and fake service commands only."""
import copy
import fcntl
import json
import os
from pathlib import Path
import subprocess
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

REPO = Path(__file__).resolve().parents[1]
HELPERS = REPO/'resource/client/ui-script'
apple = types.ModuleType('apple_direct')
exec(compile((HELPERS/'apple-direct.py').read_text(), 'apple-direct.py', 'exec'), apple.__dict__)


class AppleDirectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='mygwd-apple-test-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root/'v2dns').mkdir()
        self.config = {'dns': {'DOH': ['node.example/dq'], 'china': '223.5.5.5'},
                       'listW': {'example.cn': '198.51.100.2'},
                       'v2node': [{'domain': 'node.example'}]}
        self.core = {'dns': {'servers': [
            {'address': '127.0.0.1', 'port': 5321},
            {'address': '127.0.0.1', 'port': 5321, 'domains': ['node.example']},
            {'address': '127.0.0.1', 'port': 5321, 'domains': ['domain:google.com']},
            {'address': '127.0.0.1', 'port': 5310, 'domains': ['domain:live.com', 'domain:example.cn']},
            {'address': '127.0.0.1', 'port': 5310, 'domains': ['geosite:cn'], 'expectIPs': ['geoip:cn']}],
            'disableCache': True}, 'routing': {'rules': [{'outboundTag': 'direct'}]}}
        self.paths = (self.root/'0conf', self.root/'v2dns/config.json')
        self.write()
        self.runner = Mock(return_value=subprocess.CompletedProcess([], 0))

    def write(self):
        for path, value in zip(self.paths, (self.config, self.core)):
            path.write_text(json.dumps(value))
            path.chmod(0o600)

    def read(self):
        return tuple(json.loads(path.read_text()) for path in self.paths)

    def change(self, enabled, restart=False):
        return apple.apply(self.root, enabled, restart, runner=self.runner)

    def test_enable_disable_and_repeat_enable_restore_original_semantics(self):
        self.assertEqual(self.change(True), {'appleDirect': True})
        self.assertEqual(self.change(True), {'appleDirect': True})
        config, core = self.read()
        self.assertEqual(config['dns']['APPLEdir'], 'on')
        for domain in apple.APPLE_DOMAINS:
            self.assertEqual(core['dns']['servers'][3]['domains'].count(domain), 1)
        self.assertEqual(self.change(False), {'appleDirect': False})
        self.assertEqual(self.read(), (self.config, self.core))
        self.assertEqual(self.change(False), {'appleDirect': False})
        self.runner.assert_not_called()
        self.assertTrue(all(path.stat().st_mode & 0o777 == 0o600 for path in self.paths))

    def test_reordered_servers_receive_rules_on_domestic_dns_only(self):
        servers = self.core['dns']['servers']
        servers[0], servers[3] = servers[3], servers[0]
        self.write(); self.change(True)
        actual = self.read()[1]['dns']['servers']
        self.assertIn('geosite:apple', actual[0]['domains'])
        self.assertNotIn('domains', actual[3])
        self.assertEqual(actual[4], self.core['dns']['servers'][4])

    def test_old_wrong_index_rules_are_removed_and_moved(self):
        self.core['dns']['servers'][2]['domains'] += list(apple.APPLE_DOMAINS)
        self.write(); self.change(True)
        actual = self.read()[1]['dns']['servers']
        self.assertEqual(actual[2]['domains'], ['domain:google.com'])
        self.assertIn('geosite:apple', actual[3]['domains'])

    def test_disable_works_even_if_domestic_dns_has_been_removed(self):
        self.config['dns']['APPLEdir'] = 'on'
        self.core['dns']['servers'] = [{'address': '127.0.0.1', 'port': 5321,
                                       'domains': ['domain:other.example', *apple.APPLE_DOMAINS]}]
        self.write(); self.change(False)
        config, core = self.read()
        self.assertNotIn('APPLEdir', config['dns'])
        self.assertEqual(core['dns']['servers'][0]['domains'], ['domain:other.example'])

    def test_explicit_icloud_whitelist_is_preserved_when_switch_is_disabled(self):
        for whitelist in ({'icloud.com': '198.51.100.3'}, ['icloud.com']):
            self.config['listW'] = whitelist
            self.core['dns']['servers'][3]['domains'].append('domain:icloud.com')
            self.write(); self.change(True); self.change(False)
            self.assertIn('domain:icloud.com', self.read()[1]['dns']['servers'][3]['domains'])

    def test_missing_or_ambiguous_target_is_rejected_without_writes(self):
        for servers in ([], [copy.deepcopy(self.core['dns']['servers'][3])]*2):
            self.core['dns']['servers'] = servers
            self.write(); before = [p.read_bytes() for p in self.paths]
            with self.assertRaises(ValueError): self.change(True, restart=True)
            self.assertEqual([p.read_bytes() for p in self.paths], before)
        self.runner.assert_not_called()

    def test_invalid_json_or_domain_array_does_not_change_saved_switch(self):
        for content in ('{invalid', '{"dns":{"servers":[{"domains":null}]}}'):
            self.paths[1].write_text(content)
            before = [p.read_bytes() for p in self.paths]
            with self.assertRaises(ValueError): self.change(False, restart=True)
            self.assertEqual([p.read_bytes() for p in self.paths], before)
        self.runner.assert_not_called()

    def test_success_requires_restart_and_active_service(self):
        self.assertEqual(self.change(True, restart=True), {'appleDirect': True})
        self.assertEqual([call.args[0] for call in self.runner.call_args_list],
                         [['systemctl', 'restart', 'v2dns'], ['systemctl', 'is-active', '--quiet', 'v2dns']])

    def test_restart_failure_restores_both_files_and_reloads_previous_config(self):
        self.change(True)
        before = [p.read_bytes() for p in self.paths]
        self.runner.side_effect = [subprocess.CalledProcessError(1, 'systemctl'),
                                   subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 0)]
        with self.assertRaises(subprocess.CalledProcessError): self.change(False, restart=True)
        self.assertEqual([p.read_bytes() for p in self.paths], before)
        self.assertEqual(len(self.runner.call_args_list), 3)

    def test_inactive_service_is_a_failure_and_restores_files(self):
        before = [p.read_bytes() for p in self.paths]
        self.runner.side_effect = [subprocess.CompletedProcess([], 0), subprocess.CalledProcessError(3, 'systemctl'),
                                   subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 0)]
        with self.assertRaises(subprocess.CalledProcessError): self.change(True, restart=True)
        self.assertEqual([p.read_bytes() for p in self.paths], before)

    def test_partial_write_failure_restores_runtime_before_reporting_error(self):
        before = [p.read_bytes() for p in self.paths]
        real_atomic = apple.atomic
        def fail_config(path, data):
            if path == self.paths[0]: raise OSError('fixture write failure')
            return real_atomic(path, data)
        with patch.object(apple, 'atomic', side_effect=fail_config), self.assertRaises(OSError):
            self.change(True, restart=True)
        self.assertEqual([p.read_bytes() for p in self.paths], before)
        self.runner.assert_not_called()

    def test_failed_recovery_is_explicit(self):
        self.runner.side_effect = subprocess.CalledProcessError(1, 'systemctl')
        with self.assertRaisesRegex(RuntimeError, 'recovery was incomplete'):
            self.change(True, restart=True)

    def test_parallel_rule_deployment_is_rejected_before_writes(self):
        before = [p.read_bytes() for p in self.paths]
        descriptor = os.open(self.root, os.O_RDONLY)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError): self.change(True)
        finally:
            os.close(descriptor)
        self.assertEqual([p.read_bytes() for p in self.paths], before)

    def test_symbolic_link_config_is_rejected(self):
        external = self.root/'external.json'; self.paths[0].rename(external)
        self.paths[0].symlink_to(external)
        before = external.read_bytes()
        with self.assertRaises(ValueError): self.change(True)
        self.assertEqual(external.read_bytes(), before)

    def test_shell_entry_points_preserve_restart_and_no_argument_calls(self):
        # Execute the real wrappers with an isolated Python command adapter.
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            adapter = folder/'python3'
            adapter.write_text('#!/bin/bash\nprintf "%s\\n" "$@"\n')
            adapter.chmod(0o755)
            for name, operation in [('ui-onAPPLE', 'enable'), ('ui-offAPPLE', 'disable')]:
                for args in ([], ['r']):
                    result = subprocess.run(['bash', str(HELPERS/name), *args], capture_output=True, text=True,
                                            env=dict(os.environ, PATH=str(folder)+os.pathsep+os.environ['PATH']), timeout=5)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.splitlines(), ['/opt/de_GWD/apple-direct.py', operation]
                                     + (['--restart'] if args else []))


if __name__ == '__main__':
    unittest.main()
