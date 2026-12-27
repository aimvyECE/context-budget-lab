"""Exercise the public command, including text encodings and invalid exports."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree


class CLITests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.corpus = self.root / 'corpus'
        self.corpus.mkdir()
        self.source = self.corpus / 'a.md'
        self.output = self.root / 'output'

    def cli(self, *args, **kwargs):
        return subprocess.run([sys.executable, '-m', 'context_budget', *map(str, args)],
                              capture_output=True, text=True, encoding='utf-8', **kwargs)

    def build(self):
        return self.cli('build', self.corpus, '--query', 'battery', '--output', self.output)

    def verify(self, **kwargs):
        return self.cli('verify', self.corpus, self.output / 'receipt.json', **kwargs)

    def test_unicode_receipt_under_non_utf8_locale_and_bom(self):
        self.source.write_text('battery énergie ☀', encoding='utf-8')
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(ElementTree.parse(self.output / 'context.xml').find('passage/text').text,
                         'battery énergie ☀')
        env = dict(os.environ, LC_ALL='C', PYTHONUTF8='0', PYTHONCOERCECLOCALE='0')
        for bom in (False, True):
            if bom:
                receipt = self.output / 'receipt.json'
                receipt.write_bytes(b'\xef\xbb\xbf' + receipt.read_bytes())
            result = self.verify(env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(json.loads(result.stdout)[0]['unchanged'])

    def test_invalid_xml_does_not_replace_existing_export(self):
        self.source.write_text('battery storage', encoding='utf-8')
        self.assertEqual(self.build().returncode, 0)
        before = {file.name: file.read_bytes() for file in self.output.iterdir()}
        self.source.write_text('battery\x01 storage', encoding='utf-8')
        result = self.build()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('invalid XML 1.0 character U+0001', result.stderr)
        self.assertEqual(before, {file.name: file.read_bytes() for file in self.output.iterdir()})

    def test_invalid_xml_does_not_create_partial_output(self):
        self.source.write_text('battery\ufffe', encoding='utf-8')
        result = self.build()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertFalse(self.output.exists())

    def test_malformed_receipts_fail_with_diagnostic(self):
        self.source.write_text('battery storage', encoding='utf-8')
        self.assertEqual(self.build().returncode, 0)
        receipt = self.output / 'receipt.json'
        valid = json.loads(receipt.read_text(encoding='utf-8'))
        passage = valid['passages'][0]
        for value in ([], {'passages': None}, {'passages': [None]},
                      {'passages': [{**passage, 'start': True}]},
                      {'passages': [{**passage, 'end': 0}]},
                      {'passages': [{**passage, 'source': 12}]},
                      {'passages': [{**passage, 'excerpt_sha256': 'invalid'}]}):
            with self.subTest(value=value):
                receipt.write_text(json.dumps(value), encoding='utf-8')
                result = self.verify()
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('error: receipt', result.stderr)
                self.assertNotIn('Traceback', result.stderr)

    def test_changed_excerpt_and_empty_valid_receipt_exit_codes(self):
        self.source.write_text('battery storage', encoding='utf-8')
        self.assertEqual(self.build().returncode, 0)
        self.source.write_text('wind', encoding='utf-8')
        self.assertEqual(self.verify().returncode, 2)
        self.assertEqual(self.build().returncode, 0)
        result = self.verify()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [])
