import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock

import bundle
from orca import KEY, OrcaError, Toolkit, candidates


class PluginTests(unittest.TestCase):
    def setUp(self):
        self.installed = []
        self.grants = dict(execution='trusted-worker', capabilities=[dict(kind='notifications:show')])
        self.digest = 'a'*64
        self.commands = []
        self.tool = Toolkit('.', 'fixture-cli', self.command)

    def command(self, args, **kwargs):
        self.assertFalse(kwargs.get('shell'))
        op = args[2]
        self.commands.append(args)
        if op != 'inspect':
            self.assertIn('--environment', args)
            self.assertIn('local', args)
        if op == 'inspect':
            result = dict(valid=True, plugin=dict(pluginKey=KEY, version='1.4.3', grants=self.grants),
                          contentHash=self.digest)
        elif op == 'list':
            result = dict(plugins=self.installed)
        elif '--approve' not in args:
            error = dict(code='approval_required', data=dict(approvalFingerprint='ap1-'+'1'*64))
            return subprocess.CompletedProcess(args, 3, json.dumps(dict(ok=False, error=error)).encode())
        else:
            self.assertEqual(args[args.index('--approve')+1], 'ap1-'+'1'*64)
            self.installed = [dict(pluginKey=KEY, version='1.4.3', status='running', source=dict(contentHash=self.digest))]
            result = {}
        return subprocess.CompletedProcess(args, 0, json.dumps(dict(ok=True, result=result)).encode())

    def test_install_and_verify(self):
        review = self.tool.detect()
        self.assertEqual(review['status'], 'missing')
        self.assertFalse(any('install' in cmd for cmd in self.commands))
        final = self.tool.install(review)
        self.assertEqual(final['current'], '1.4.3')
        self.assertFalse(final['upgrade'])
        self.assertEqual(sum('--approve' in cmd for cmd in self.commands), 1)

    def test_no_downgrade_or_dev_override(self):
        self.installed = [dict(pluginKey=KEY, version='1.5.0', status='disabled')]
        review = self.tool.detect()
        self.assertFalse(review['upgrade'])
        with self.assertRaises(OrcaError):
            self.tool.install(review)
        self.installed[0]['isDev'] = True
        with self.assertRaises(OrcaError):
            self.tool.detect()
        self.assertFalse(any('install' in cmd for cmd in self.commands))

    def test_upgrade_and_changed_source(self):
        self.installed = [dict(pluginKey=KEY, version='1.4.2', status='running')]
        review = self.tool.detect()
        self.assertTrue(review['upgrade'])
        self.digest = 'b'*64
        with self.assertRaises(OrcaError):
            self.tool.install(review)
        self.assertFalse(any('install' in cmd for cmd in self.commands))
        self.assertEqual(self.tool.install(self.tool.detect())['current'], '1.4.3')

    def test_permissions_and_cli_failure(self):
        self.grants['capabilities'].append(dict(kind='unexpected'))
        with self.assertRaises(OrcaError):
            self.tool.detect()
        self.tool.execute = Mock(side_effect=subprocess.TimeoutExpired('fixture', 1))
        with self.assertRaises(OrcaError):
            self.tool.detect()

    def test_platform_candidates(self):
        home = Path.home()
        for platform, expected in [('win32','orca.exe'), ('darwin','orca'), ('linux','orca')]:
            self.assertEqual(next(candidates(platform, home, {})).name, expected)

    def test_clean_bundle(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = bundle.extract(directory)
            self.assertTrue((folder/'main.mjs').exists())
            self.assertFalse(any(p.name in ('dependencies', 'settings.json', 'config.json') for p in folder.rglob('*')))
            self.assertEqual(json.loads((folder/'orca-plugin.json').read_bytes())['id'], 'toolkit')
