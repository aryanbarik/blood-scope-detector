from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from blood_scope_detector.inputs import decimal, seed_value, steam_tf_dir, tf_directory


class Inputs(unittest.TestCase):
    def test_full_width(self):
        for n in (0, 4294967296, 18446744073709551615):
            self.assertEqual(seed_value(str(n)), n)
        for text in ('18446744073709551616', '-1', '0x10', '1_0', '０', '1.5', '', '+3'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                seed_value(text)
        with self.assertRaises(ValueError):
            decimal('Valve')

    def test_alternate_library_and_manifest(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            library = root / 'Secondary Library'
            apps = library / 'steamapps'
            apps.mkdir(parents=True)
            (root / 'libraryfolders.vdf').write_text(f'"libraryfolders"\n{{\n"1"\n{{\n"path" "{library}"\n"apps"\n{{\n"440" "1"\n}}\n}}\n}}\n')
            (apps / 'appmanifest_440.acf').write_text('"AppState"\n{\n"installdir" "Alternative Name"\n}\n')
            target = apps / 'common' / 'Alternative Name' / 'tf'
            target.mkdir(parents=True)
            self.assertEqual(tf_directory(steam_tf_dir(root)), target)
            with self.assertRaisesRegex(ValueError, 'does not exist'):
                tf_directory(root / 'absent')
