import base64
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import gateway
import client_update
import updates


class Updates(unittest.TestCase):
    def setUp(self):
        self.key = Ed25519PrivateKey.generate()
        self.public = base64.b64encode(self.key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).decode()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.worker = updates.Updater(self.root)
        self.worker.enabled = True

    def sign(self, record):
        raw = json.dumps(record).encode()
        return json.dumps(dict(body=base64.b64encode(raw).decode(),
                               signature=base64.b64encode(self.key.sign(raw)).decode())).encode()

    def manifest(self, archive, release='1.1.0'):
        return self.sign(dict(version=release, assets={'web.zip':hashlib.sha256(archive).hexdigest()}))

    def test_deny_wrong_key_modified_file_and_downgrade(self):
        doc = self.manifest(b'good')
        with self.assertRaises(Exception):
            updates.verify(doc)
        with patch.object(updates, 'KEY', self.public):
            with patch.object(updates, 'fetch', side_effect=[doc, b'wrong']), self.assertRaises(ValueError):
                self.worker.check()
            self.assertIsNone(self.worker.pending())
            with patch.object(updates, 'fetch', return_value=self.manifest(b'', '0.9.9')) as fetch:
                self.worker.check()
                self.assertEqual(fetch.call_count, 1)
            with patch.object(updates, 'fetch', side_effect=OSError()):
                with self.assertRaises(OSError):
                    self.worker.check()
            self.assertIsNone(self.worker.pending())

    def test_smoke_failure_rollback_then_real_upgrade(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as out:
            out.writestr('mcp-harbor/app.py', 'raise SystemExit(9)')
        bad = buf.getvalue()
        with zipfile.ZipFile(buf := io.BytesIO(), 'w') as out:
            out.writestr('mcp-harbor/app.py', 'import os; assert os.environ["HARBOR_EXPECTED_VERSION"] == "1.1.0"')
        good = buf.getvalue()
        with patch.object(updates, 'KEY', self.public):
            with patch.object(updates, 'fetch', side_effect=[self.manifest(bad), bad]), self.assertRaises(Exception):
                self.worker.check()
            self.assertIsNone(self.worker.pending())
            with patch.object(updates, 'fetch', side_effect=[self.manifest(good), good]):
                self.worker.check()
            self.assertTrue(Path(self.worker.pending()[-1]).is_file())
            self.assertEqual(self.worker.ready, self.worker.pending())
            with patch.object(updates, 'VERSION', '1.1.0'):
                self.assertIsNone(self.worker.pending())

    def test_client_matches_publisher_and_uses_own_channel(self):
        packet = updates.client_update(gateway.HERE, 0)
        record = updates.verify(json.dumps(packet))
        self.assertEqual(record, updates.client_record(gateway.HERE))
        self.assertEqual(client_update.KEY, updates.KEY)
        self.assertEqual(updates.client_update(gateway.HERE, record['revision']), {})
        with self.assertRaises(ValueError):
            updates.client_update(gateway.HERE, True)
        with self.assertRaises(PermissionError):
            client_update.refresh({}, lambda: False, 1, self.root/'cache')
        if sys.platform == 'linux':
            self.assertEqual(client_update.verify(json.dumps(packet).encode()), record)

    @unittest.skipUnless(sys.platform == 'linux', 'Linux adapter requires OpenSSL 3')
    def test_client_accepts_signed_upgrade_only_and_rechecks_cached_code(self):
        cache = self.root/'cache'
        record = updates.client_record(gateway.HERE)
        packet = self.sign(record)
        with patch.object(client_update, 'KEY', self.public), patch.object(client_update, 'request') as get:
            get.return_value = packet
            args = ({'uid':os.geteuid()}, lambda: True, 0, cache)
            revision, handler = client_update.refresh(*args)
            self.assertEqual(revision, record['revision'])
            self.assertEqual(handler({}, {'method':'ping'}), {})
            get.side_effect = OSError()
            self.assertEqual(client_update.refresh(*args)[0], revision)
            cache.write_bytes(packet[:-4])
            self.assertIsNone(client_update.refresh(*args))


if __name__ == '__main__':
    unittest.main()
