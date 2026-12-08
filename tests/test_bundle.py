import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from blood_scope_detector.bundle import StandaloneBundle, export_bundle
from blood_scope_detector.detector import detect
from decimal import Decimal


@unittest.skipUnless(os.environ.get('TF2_DIR'), 'requires TF2_DIR')
class BundleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = TemporaryDirectory()
        cls.bundle_path = Path(cls._tmp.name) / 'blood_scope_bundle.npz'
        cls.tf_dir = Path(os.environ['TF2_DIR'])
        cls.summary = export_bundle(cls.tf_dir, cls.bundle_path)
        cls.bundle = StandaloneBundle(cls.bundle_path)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_bundle_is_compact_and_complete(self):
        self.assertLess(self.summary['bytes'], 3_000_000)
        self.assertGreaterEqual(self.summary['paints'], 177)
        self.assertLessEqual(self.summary['unique_trees'], 30)
        self.assertEqual(self.summary['lens_texels'], 11586)
        # FN / MW short-circuit to profile 0; standard War Paints share one profile
        self.assertEqual(self.bundle.profile_id(305, 'factory-new'), 0)
        self.assertEqual(self.bundle.profile_id(305, 'minimal-wear'), 0)
        self.assertEqual(self.bundle.profile_id(109, 'battle-scarred'), self.bundle.profile_id(305, 'battle-scarred'))
        self.assertEqual(self.bundle.profile_id(305, 'battle-scarred'), self.bundle.profile_id(437, 'battle-scarred'))
        # Custom-blood and legacy skins have distinct profiles
        distinct = {
            self.bundle.profile_id(p, 'battle-scarred')
            for p in (305, 427, 14, 64, 66, 78)
        }
        self.assertEqual(len(distinct), 6)

    def test_exact_parity_with_retail_cases(self):
        cases = json.loads((Path(__file__).parent / 'data' / 'retail_cases.json').read_text())
        for case in cases:
            with self.subTest(case=case):
                seed = int(case['seed'])
                expected = detect(self.tf_dir, case['paint'], case['wear'], case['team'], seed, Decimal(95))
                actual = self.bundle.detect(case['paint'], case['wear'], case['team'], seed, Decimal(95))
                self.assertEqual(actual, expected)

    def test_exact_parity_across_blood_textures_and_extreme_seeds(self):
        from blood_scope_detector.compositor import Textures, render_blood
        from blood_scope_detector.detector import classify
        from blood_scope_detector.geometry import lens_texels
        from blood_scope_detector.recipes import Recipes

        recipes = Recipes(self.tf_dir)
        textures = Textures(recipes)
        x, y = lens_texels(self.tf_dir, 2048, 2048)
        for paint in (14, 64, 66, 82, 109, 287, 302, 400, 427):
            for wear in ('factory-new', 'well-worn', 'battle-scarred'):
                graph = recipes.resolve(paint, wear, 'red')
                for seed in (0, 32896, 4294967296, 18446744073709551615):
                    with self.subTest(paint=paint, wear=wear, seed=seed):
                        expected = classify(render_blood(graph, textures, seed, x, y), Decimal(95))
                        actual = self.bundle.detect(paint, wear, 'red', seed, Decimal(95))
                        self.assertEqual(actual, expected)

    def test_cli_bundle_flag_and_env_var_without_retail_imports(self):
        # Run in a fresh subprocess and verify srctools/protobuf/PIL are never imported!
        code = (
            "import sys, json; "
            "from pathlib import Path; "
            "from blood_scope_detector.bundle import StandaloneBundle; "
            f"b = StandaloneBundle(Path({str(self.bundle_path)!r})); "
            "res = b.detect(305, 'battle-scarred', 'red', 32896); "
            "bad = [m for m in ('srctools', 'google.protobuf', 'PIL') if m in sys.modules]; "
            "assert not bad, f'unexpected retail imports: {bad}'; "
            "print(json.dumps(res.record()))"
        )
        proc = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)['category'], 'full')

        # CLI --bundle flag
        proc2 = subprocess.run(
            [sys.executable, '-m', 'blood_scope_detector', '32896', '--paint', '305', '--wear', 'battle-scarred', '--bundle', str(self.bundle_path)],
            capture_output=True, text=True,
        )
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertEqual(json.loads(proc2.stdout)['category'], 'full')

        # CLI BLOOD_SCOPE_BUNDLE env var (532608 is 99.27% -> full under default >=99% threshold)
        env = dict(os.environ, BLOOD_SCOPE_BUNDLE=str(self.bundle_path))
        proc3 = subprocess.run(
            [sys.executable, '-m', 'blood_scope_detector', '532608', '--paint', '305', '--wear', 'battle-scarred'],
            capture_output=True, text=True, env=env,
        )
        self.assertEqual(proc3.returncode, 0, proc3.stderr)
        self.assertEqual(json.loads(proc3.stdout)['category'], 'full')

        # Rejects both --bundle and --tf-dir
        proc4 = subprocess.run(
            [sys.executable, '-m', 'blood_scope_detector', '32896', '--paint', '305', '--wear', 'battle-scarred',
             '--bundle', str(self.bundle_path), '--tf-dir', str(self.tf_dir)],
            capture_output=True, text=True,
        )
        self.assertNotEqual(proc4.returncode, 0)
        self.assertEqual(proc4.stdout, '')
