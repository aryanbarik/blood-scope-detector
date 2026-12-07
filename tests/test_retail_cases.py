"""Compare the real CLI to independently inspected retail applications."""
import json
import os
from pathlib import Path
import unittest

from .test_cli import call


@unittest.skipUnless(os.environ.get('TF2_DIR'), 'requires TF2_DIR')
class RetailCases(unittest.TestCase):
    def test_inspected_cases(self):
        cases = json.loads((Path(__file__).parent / 'data' / 'retail_cases.json').read_text())
        self.assertTrue(cases, 'no native preview labels available')
        for case in cases:
            with self.subTest(case=case):
                self.assertIsInstance(case['seed'], str)
                self.assertIs(type(case['expected']), bool)
                self.assertTrue(case['build'])
                result = call(case['seed'], '--paint', case['paint'], '--wear', case['wear'], '--team', case['team'], '--tf-dir', os.environ['TF2_DIR'])
                self.assertEqual(result.returncode, 0, result.stderr)
                output = json.loads(result.stdout)
                self.assertEqual(output['category'] == 'full', case['expected'])
                if case.get('category') in ('clean', 'partial', 'almost-full', 'full'):
                    self.assertEqual(output['category'], case['category'])
