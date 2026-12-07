import os
from pathlib import Path
import unittest

from blood_scope_detector.recipes import Recipes, WEARS, normalize_texture_path


class NormalizeTests(unittest.TestCase):
    def test_texture_path_normalization(self):
        self.assertEqual(
            normalize_texture_path(r'patterns\workshop\smissmas_2017\527694724\527694724_miami_assistance.tga'),
            'materials/patterns/workshop/smissmas_2017/527694724/527694724_miami_assistance.vtf',
        )
        self.assertEqual(
            normalize_texture_path('materials/patterns/paint_blood.vtf'),
            'materials/patterns/paint_blood.vtf',
        )
        self.assertEqual(
            normalize_texture_path('patterns/paint_blood'),
            'materials/patterns/paint_blood.vtf',
        )


@unittest.skipUnless(os.environ.get('TF2_DIR'), 'requires TF2_DIR')
class RetailRecipeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recipes = Recipes(Path(os.environ['TF2_DIR']))

    def test_resolve_all_applicable_sniper_paints_and_wears(self):
        paints = self.recipes.supported_paints()
        # 163 modern War Paints + 14 legacy Gun Mettle & Tough Break Sniper Rifle skins
        self.assertGreaterEqual(len(paints), 177)
        blood_textures = set()
        for paint in paints:
            for wear in WEARS:
                graph = self.recipes.resolve(paint, wear, 'red')
                self.assertEqual((graph.width, graph.height), (2048, 2048))
                stack = [graph.root]
                while stack:
                    node = stack.pop()
                    if node.is_blood:
                        blood_textures.add(node.params.get('texture', ''))
                    stack.extend(node.children)
        self.assertIn('patterns/paint_blood', blood_textures)
        self.assertIn('patterns/paint_blood_buckets', blood_textures)
        self.assertIn('patterns/paint_blood_buckets_yeti', blood_textures)
        self.assertIn('patterns/yeti/banana_blood_buckets', blood_textures)
        # Base pattern 'patterns/autumn/bone_blood' on Boneyard (64) must NOT be treated as wear blood
        self.assertNotIn('patterns/autumn/bone_blood', blood_textures)

    def test_team_specific_cache_is_separate(self):
        red = self.recipes.resolve(102, 'battle-scarred', 'red')
        blu = self.recipes.resolve(102, 'battle-scarred', 'blu')
        self.assertIsNot(red, blu)
        self.assertTrue(red.has_team_textures)
        self.assertEqual(red.team, 'red')
        self.assertEqual(blu.team, 'blu')

    def test_rejects_unknown_or_inapplicable_paint(self):
        with self.assertRaises(KeyError):
            self.recipes.resolve(4294967295, 'battle-scarred', 'red')
        # Paint 0 is Gun Mettle Red Rock Roscoe (Pistol only), not applicable to Sniper Rifle
        with self.assertRaises(ValueError):
            self.recipes.resolve(0, 'battle-scarred', 'red')

    def test_wear_slots_change_blood_texture(self):
        fn = self.recipes.resolve(109, 'factory-new', 'red')
        bs = self.recipes.resolve(109, 'battle-scarred', 'red')
        fn_blood = [n.params['texture'] for n in fn.root.children if n.is_blood]
        bs_blood = [n.params['texture'] for n in bs.root.children if n.is_blood]
        self.assertEqual(fn_blood, ['patterns/blank_white'])
        self.assertEqual(bs_blood, ['patterns/paint_blood_buckets_yeti'])
