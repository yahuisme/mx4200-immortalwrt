"""Source provenance failures retain diagnostics without authorizing publication."""
import json
from pathlib import Path
import tempfile
import unittest
import test_record_contract as records


class SourceProvenanceTests(unittest.TestCase):
    def test_missing_or_invalid_custom_provenance_is_rejected(self):
        helper = records.RecordContract()
        for value in (None, '', 'yahuisme/packages\thttps://github.com/yahuisme/packages.git\t' + '0' * 40 + '\n',
                      'yahuisme/packages\thttps://example.invalid/packages.git\t' + 'a' * 40 + '\n'):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                helper.fixture(base)
                log = base / '.custom-revisions.tsv'
                if value is None:
                    log.unlink()
                else:
                    log.write_text(value)
                result = helper.run_record(base)
                self.assertNotEqual(result.returncode, 0)
                record = json.loads((base / 'record/build.json').read_text())
                self.assertEqual(record['custom_sources'], [])
                self.assertTrue(record['source'])
                self.assertTrue(record['external_packages'])
                errors = json.loads((base / 'record/diagnostics.json').read_text())['errors']
                self.assertTrue(any('Custom package provenance invalid' in error for error in errors))
