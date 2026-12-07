import os
from pathlib import Path
import unittest

import numpy as np

from blood_scope_detector.compositor import (
    Textures,
    UniformRandomStream,
    assign_random_params,
    render_blood,
    split_seed_bits,
)
from blood_scope_detector.recipes import Graph, Node, Recipes


class SeedAndRngTests(unittest.TestCase):
    def test_seed_bit_interleaving(self):
        # Even bits -> stream 0, odd bits -> stream 1
        self.assertEqual(split_seed_bits(0), (0, 0))
        self.assertEqual(split_seed_bits(1), (1, 0))
        self.assertEqual(split_seed_bits(2), (0, 1))
        self.assertEqual(split_seed_bits(0xFFFFFFFFFFFFFFFF), (0xFFFFFFFF, 0xFFFFFFFF))
        # High bits differ while low 32 bits match
        a = split_seed_bits(42)
        b = split_seed_bits((1 << 32) + 42)
        self.assertNotEqual(a, b)

    def test_stream_determinism_and_int32_min(self):
        s1 = UniformRandomStream(0x80000000)
        s2 = UniformRandomStream(0x80000000)
        vals1 = [s1.random_float(0.0, 1.0) for _ in range(10)]
        vals2 = [s2.random_float(0.0, 1.0) for _ in range(10)]
        self.assertEqual(vals1, vals2)
        for v in vals1:
            self.assertGreaterEqual(v, 0.0)
            self.assertLess(v, 1.0)

    def test_stream_alternation_skips_select_nodes(self):
        # Root combine (stream 0) -> select (no RNG) -> leaf (stream 1)
        leaf = Node(op='texture_lookup', params={'texture': 'a', 'rotation': '0 360'}, var_sources={})
        sel = Node(op='select', params={'groups': 'g'}, var_sources={}, select=(16,))
        root = Node(op='combine_multiply', params={}, var_sources={}, children=(sel, leaf))
        assigned = assign_random_params(root, seed=123456789)
        # Verify leaf used stream 1 (odd bits), NOT stream 0
        _, odd = split_seed_bits(123456789)
        s1 = UniformRandomStream(odd)
        s1.random_float(0.0, 0.0)  # translate_u
        s1.random_float(0.0, 0.0)  # translate_v
        expected_rot = s1.random_float(0.0, 360.0)
        mat = assigned[id(leaf)].uv_matrix
        actual_rot = np.degrees(np.arctan2(mat[1, 0], mat[0, 0])) % 360.0
        self.assertAlmostEqual(actual_rot, expected_rot % 360.0, places=3)


@unittest.skipUnless(os.environ.get('TF2_DIR'), 'requires TF2_DIR')
class RetailCompositorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recipes = Recipes(Path(os.environ['TF2_DIR']))
        cls.textures = Textures(cls.recipes)

    def test_same_seed_different_kits_produce_different_blood_masks(self):
        g1 = self.recipes.resolve(109, 'battle-scarred', 'red')
        g2 = self.recipes.resolve(427, 'battle-scarred', 'red')
        grid = np.linspace(0, 2047, 64, dtype=np.int32)
        xx, yy = np.meshgrid(grid, grid)
        x, y = xx.ravel(), yy.ravel()
        m1 = render_blood(g1, self.textures, 1234567890123456789, x, y)
        m2 = render_blood(g2, self.textures, 1234567890123456789, x, y)
        self.assertFalse(np.allclose(m1, m2))

    def test_high_seed_bits_affect_rendered_blood(self):
        g = self.recipes.resolve(109, 'battle-scarred', 'red')
        grid = np.linspace(0, 2047, 64, dtype=np.int32)
        xx, yy = np.meshgrid(grid, grid)
        x, y = xx.ravel(), yy.ravel()
        m_low = render_blood(g, self.textures, 42, x, y)
        # Bit 33 is an odd bit in the upper 32 bits, feeding stream 1 (the blood node).
        m_high = render_blood(g, self.textures, (1 << 33) + 42, x, y)
        self.assertFalse(np.allclose(m_low, m_high))

    def test_factory_new_is_clean(self):
        g = self.recipes.resolve(109, 'factory-new', 'red')
        x = np.arange(0, 2048, 32, dtype=np.int32)
        y = np.arange(0, 2048, 32, dtype=np.int32)
        m = render_blood(g, self.textures, 0, x, y)
        self.assertTrue(np.all(m == 0.0))

    def test_extreme_seeds_evaluate_cleanly(self):
        g = self.recipes.resolve(109, 'battle-scarred', 'red')
        x = np.array([100, 500, 1000], dtype=np.int32)
        y = np.array([100, 500, 1000], dtype=np.int32)
        for seed in (0, 4294967296, (1 << 64) - 1):
            m = render_blood(g, self.textures, seed, x, y)
            self.assertTrue(np.isfinite(m).all())
            self.assertGreaterEqual(float(m.min()), 0.0)
            self.assertLessEqual(float(m.max()), 1.0)
