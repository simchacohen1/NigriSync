"""/sync-marks accepts every Nigri class the website links to, finds each boy's Nigri id before anything is created,
and never talks to the real Nigri (run_marks_sync is replaced)."""
import os
import sys
import types
import unittest
from unittest import mock

os.environ.setdefault('NIGRI_SYNC_API_KEY', 'test-key')
from contextlib import contextmanager
try:
    import fcntl  # noqa: F401  (Linux, where the tests run in CI)
except ImportError:
    sys.modules['fcntl'] = types.ModuleType('fcntl')   # Windows laptops only; the slot is replaced below anyway
import browser_runtime


@contextmanager
def _no_slot(): yield


browser_runtime.browser_slot = _no_slot   # the real slot uses fcntl (Linux only); no browser is ever started here
import app as server
import nigri_marks_sections as M
import nigri_playwright as NP

# The 18 Nigri classes the website links to (shared/nigri-class-sections.json in B3-games, same list).
WEBSITE_SECTIONS = ['B2 ET', 'B2 WT', 'B3 ET', 'B3 WT', 'B4 ET 1', 'B4 ET 2', 'B4 WT', 'B5 ET', 'B5 WT', 'B6 ET 1', 'B6 ET 2',
                    'B6 WT', 'B7 ET 1', 'B7 ET 2', 'B7 WT', 'B8 ET 1', 'B8 ET 2', 'B8 WT']


class FakeStore:
    def __init__(self, ids): self.ids = ids
    def read(self): return {'saved': True, 'ids': self.ids}


class MarksSections(unittest.TestCase):
    def post(self, body, saved=None, builtin=None):
        calls = []
        def fake_run(**kw): calls.append(kw); return {'test_id': '1', 'results': ['Mark created (testID=1)']}
        client = server.app.test_client()
        with mock.patch.object(server, 'run_marks_sync', fake_run), \
             mock.patch.object(server, 'nigri_authorized', lambda *a, **k: True), \
             mock.patch('nigri_login_routes._get_student_ids_store', lambda: FakeStore(saved or {})):
            r = client.post('/sync-marks', json=body)
        return r, calls

    def body(self, section, students):
        return {'class_section': section, 'topic': 'Chumash', 'test_name': 'Weekly Quiz', 'students': students}

    def test_list_matches_the_website_list_exactly(self):
        self.assertEqual(sorted(M.NIGRI_CLASS_SECTIONS), sorted(WEBSITE_SECTIONS))
        self.assertEqual(len(set(M.NIGRI_CLASS_SECTIONS)), 18)

    def test_every_website_class_is_known_and_b3_is_still_built_in(self):
        for s in WEBSITE_SECTIONS: self.assertTrue(M.is_known_section(s), s)
        self.assertIn('B3 ET', NP.MARKS_GRADE_IDS); self.assertIn('B3 WT', NP.MARKS_GRADE_IDS)
        for bad in ('B5 ET Morning', 'B9 ET', 'b5 et', '', None): self.assertFalse(M.is_known_section(bad), bad)

    def test_run_marks_sync_gate_no_longer_says_unknown_for_b5_et(self):
        # Gate only: it must get past the class check (and fail later at the unrelated mark type check), never at the class.
        for s in WEBSITE_SECTIONS:
            with self.assertRaises(ValueError) as cm: NP.run_marks_sync(s, 'Chumash', 't', [], mark_type='bogus')
            self.assertIn('mark_type', str(cm.exception), s)
        with self.assertRaises(ValueError) as cm: NP.run_marks_sync('B9 ET', 'Chumash', 't', [])
        self.assertIn('Unknown class_section: B9 ET', str(cm.exception))

    def test_b5_et_boy_goes_through_with_his_saved_nigri_id(self):
        r, calls = self.post(self.body('B5 ET', [{'name': 'Cheruff Eliyahu', 'student_id': 'eliyahu_cheruff', 'mark': 8, 'attendance': 'present'}]),
                             saved={'eliyahu_cheruff': '24999'})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(calls[0]['class_section'], 'B5 ET')
        self.assertEqual(calls[0]['child_ids'], {'Cheruff Eliyahu': '24999'})

    def test_b3_boys_need_no_saved_ids_and_nothing_is_read(self):
        name = next(iter(NP.REWARDS_CHILD_IDS))
        with mock.patch('nigri_login_routes._get_student_ids_store', side_effect=AssertionError('must not read')):
            calls = []
            with mock.patch.object(server, 'run_marks_sync', lambda **kw: calls.append(kw) or {'test_id': '1', 'results': []}), \
                 mock.patch.object(server, 'nigri_authorized', lambda *a, **k: True):
                r = server.app.test_client().post('/sync-marks', json=self.body('B3 ET', [{'name': name, 'mark': 5}]))
        self.assertEqual(r.status_code, 200); self.assertEqual(calls[0]['child_ids'], {})

    def test_boy_without_a_saved_id_stops_before_anything_is_created(self):
        r, calls = self.post(self.body('B5 ET', [{'name': 'Cheruff Eliyahu', 'student_id': 'eliyahu_cheruff', 'mark': 8},
                                                  {'name': 'Nobody Known', 'student_id': 'nobody', 'mark': 7}]),
                             saved={'eliyahu_cheruff': '24999'})
        self.assertEqual(r.status_code, 422); self.assertEqual(calls, [])
        d = r.get_json()['detail']; self.assertIn('Nobody Known', d); self.assertNotIn('Cheruff', d); self.assertIn('Nothing was marked as sent', d)

    def test_unknown_class_stops_before_anything_is_created(self):
        r, calls = self.post(self.body('B9 ET', [{'name': 'X Y', 'student_id': 'x_y', 'mark': 1}]), saved={'x_y': '1'})
        self.assertEqual(r.status_code, 500); self.assertEqual(calls, []); self.assertIn('Unknown class_section: B9 ET', r.get_json()['detail'])

    def test_resolve_child_ids_ignores_a_bad_saved_value(self):
        ids, missing = M.resolve_child_ids([{'name': 'A B', 'student_id': 'a'}], {}, {'a': 'not-a-number'})
        self.assertEqual(ids, {}); self.assertEqual(missing, ['A B'])

    def test_fill_student_mark_uses_the_given_child_id_for_a_non_b3_boy(self):
        page = mock.MagicMock()
        NP.fill_student_mark(page, 'Cheruff Eliyahu', mark=9, child_id='24999')
        self.assertIn('testChild_24999_mark', str(page.locator.call_args_list))
        with self.assertRaises(RuntimeError): NP.fill_student_mark(page, 'Cheruff Eliyahu', mark=9)


if __name__ == '__main__':
    unittest.main()


class B3Unchanged(unittest.TestCase):
    def test_b3_with_an_unlisted_boy_is_not_stopped_by_the_new_check(self):
        self.assertFalse(M.student_ids_needed('B3 ET', [{'name': 'Fake Boy'}], {}))
        self.assertTrue(M.student_ids_needed('B5 ET', [{'name': 'Fake Boy'}], {}))
        self.assertFalse(M.student_ids_needed('B5 ET', [{'name': 'Known'}], {'Known': '1'}))
