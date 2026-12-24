"""The built-in B3 lists (read from the source, so no browser is needed): the names are the ones the website sends."""
import ast
import unittest
from pathlib import Path

SOURCE = (Path(__file__).resolve().parents[1] / 'nigri_playwright.py').read_text(encoding='utf-8')
LISTS = {t.id: ast.literal_eval(n.value) for n in ast.parse(SOURCE).body if isinstance(n, ast.Assign)
         for t in n.targets if isinstance(t, ast.Name) and t.id in ('REWARDS_CHILD_IDS', '_MARKS_CLASS_STUDENTS')}
IDS, CLASSES = LISTS['REWARDS_CHILD_IDS'], LISTS['_MARKS_CLASS_STUDENTS']


class B3RosterTests(unittest.TestCase):
    def test_sholom_levertov_is_in_b3_et_only(self):
        self.assertIn('Levertov Sholom', IDS)          # spelled as record_pesukim/weekly-nigri-roster.js sends it
        self.assertIn('Levertov Sholom', CLASSES['B3 ET'])
        self.assertNotIn('Levertov Sholom', CLASSES['B3 WT'])

    def test_every_boy_has_his_own_number_and_one_class(self):
        self.assertEqual(len(set(IDS.values())), len(IDS))
        self.assertTrue(all(v.isdigit() for v in IDS.values()))
        self.assertFalse(CLASSES['B3 ET'] & CLASSES['B3 WT'])
        self.assertEqual(CLASSES['B3 ET'] | CLASSES['B3 WT'], set(IDS))


if __name__ == '__main__':
    unittest.main()
