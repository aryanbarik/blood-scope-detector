import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


def call(seed, *args):
    return subprocess.run([sys.executable, '-m', 'blood_scope_detector', str(seed), *map(str, args)], capture_output=True, text=True)


class Command(unittest.TestCase):
    def test_rejects_invalid_inputs_without_classifying(self):
        valid = ('--wear', 'well-worn', '--paint', '109')
        for args in [('18446744073709551616', *valid), ('-1', *valid), ('1e9', *valid),
                     ('0', '--wear', 'well-worn'), ('0', '--paint', '109'),
                     ('0', '--paint', '109', '--wear', 'used'), ('0', *valid, '--almost-full', 'NaN'),
                     ('0', *valid, '--almost-full', '100'), ('0', *valid, '--team', 'blue')]:
            with self.subTest(args=args):
                result = call(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, '')
                self.assertIn('error:', result.stderr)

    def test_missing_retail_data(self):
        with TemporaryDirectory() as empty:
            result = call(0, '--paint', 109, '--wear', 'battle-scarred', '--tf-dir', empty)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')
        self.assertTrue(result.stderr.strip())
        self.assertNotIn('Traceback', result.stderr)

    @unittest.skipUnless(os.environ.get('TF2_DIR'), 'requires TF2_DIR')
    def test_real_inputs(self):
        tf = Path(os.environ['TF2_DIR'])
        for seed, grade in ((0, 'factory-new'), (4294967296, 'well-worn'), (18446744073709551615, 'battle-scarred')):
            with self.subTest(seed=seed):
                result = call(seed, '--paint', 109, '--wear', grade, '--tf-dir', tf)
                self.assertEqual(result.returncode, 0, result.stderr)
                obj = json.loads(result.stdout)
                self.assertGreater(obj['lens_texels'], 0)
                self.assertEqual(obj['coverage_percent'], 100 * obj['covered_texels'] / obj['lens_texels'])
                self.assertIn(obj['category'], ('clean', 'partial', 'almost-full', 'full'))
                self.assertEqual(obj['category'] == 'full', obj['covered_texels'] == obj['lens_texels'])
        result = call(0, '--paint', 4294967295, '--wear', 'field-tested', '--tf-dir', tf)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')
        self.assertNotIn('Traceback', result.stderr)
