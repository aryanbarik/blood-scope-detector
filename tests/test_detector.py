from decimal import Decimal
import unittest

import numpy as np

from blood_scope_detector.detector import classify


class CoverageTests(unittest.TestCase):
    def test_full_and_almost_full_thresholds(self):
        lens = np.full(10000, 0.5, dtype=np.float32)
        self.assertEqual(classify(lens).record(), {'covered_texels': 10000, 'lens_texels': 10000, 'category': 'full', 'coverage_percent': 100.0})
        # 99.00% -> full by default (>= 99%)
        lens[:100] = np.nextafter(np.float32(0.5), np.float32(0))
        self.assertEqual((classify(lens).category, classify(lens).coverage_percent), ('full', 99.0))
        # 98.99% -> almost-full (90%-99%)
        lens[100] = 0
        self.assertEqual((classify(lens).category, classify(lens).coverage_percent), ('almost-full', 98.99))
        # Strict --full 100 still works when requested
        self.assertEqual(classify(np.concatenate([np.full(9999, 0.5, dtype=np.float32), np.zeros(1, dtype=np.float32)]), full=Decimal(100)).category, 'almost-full')

    def test_only_lens_contributes(self):
        rim = np.ones((8, 8))
        rim[2:6, 2:6] = 0
        self.assertEqual(classify(rim[2:6, 2:6]).category, 'clean')

    def test_cutoff_and_partial(self):
        lens = np.ones(100); lens[:10] = 0  # 90%
        self.assertEqual(classify(lens).category, 'almost-full')
        self.assertEqual(classify(lens, Decimal('90.01')).category, 'partial')
        lens[10] = 0  # 89%
        self.assertEqual(classify(lens).category, 'partial')
        self.assertEqual(classify(lens, Decimal(85)).category, 'almost-full')
        lens[:] = 0; lens[-1] = 1
        self.assertEqual(classify(lens).coverage_percent, 1)

    def test_invalid_mask_is_not_clean(self):
        for values in ([], [np.nan], [np.inf], [-0.01], [1.01]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                classify(np.array(values))
