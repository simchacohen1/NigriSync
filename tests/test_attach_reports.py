"""/attach-reports: adds PDFs to a mark that already exists, never makes a mark, never touches marks/status/comments.
Everything runs against a fake Nigri page; the real Nigri is never contacted."""
import base64
import os
import sys
import types
import unittest
from contextlib import contextmanager
from unittest import mock

os.environ.setdefault('NIGRI_SYNC_API_KEY', 'test-key')
try:
    import fcntl  # noqa: F401
except ImportError:
    sys.modules['fcntl'] = types.ModuleType('fcntl')
import browser_runtime


@contextmanager
def _no_slot(): yield


browser_runtime.browser_slot = _no_slot
import app as server
import nigri_attach_reports as A
from nigri_marks_sections import is_known_section

PDF = b'%PDF-1.4 fake report'
B64 = base64.b64encode(PDF).decode()
IDS = {'Gourarie Yossi': '101', 'Lapine Moshe': '102', 'Notik Kehos': '103'}


def body(**over):
    b = {'test_id': '13717', 'class_section': 'B3 ET', 'test_name': 'Shoroshim Week 12',
         'students': [{'name': 'Gourarie Yossi', 'report_base64': B64, 'report_filename': 'Gourarie Yossi - Shoroshim Week 12.pdf'},
                      {'name': 'Lapine Moshe', 'report_base64': B64, 'report_filename': 'Lapine Moshe - Shoroshim Week 12.pdf'}]}
    b.update(over)
    return b


# ---------------- a fake Nigri mark page ----------------
class Loc:
    def __init__(self, page, sel): self.page, self.sel = page, sel
    def count(self): return 1 if self.page.has(self.sel) else 0
    @property
    def first(self): return self
    def input_value(self): return self.page.values.get(self.sel, '')
    def evaluate(self, js):
        if 'selectedOptions' in js: return self.page.grade
        if self.sel in self.page.n.filed: return '<td><a href="/files/x.pdf">x.pdf</a><input type="file"></td>'
        return self.page.cells.get(self.sel, '<td><input type="file"></td>')
    def set_input_files(self, f):
        self.page.files[self.sel] = f
        if self.page.side_effect: self.page.values['input[name="testChild_101_mark"]'] = '0'   # a page script changing a mark


class FakePage:
    def __init__(self, nigri):
        self.n = nigri; self.url = ''; self.values = dict(nigri.values); self.files = {}; self.cells = nigri.cells
        self.grade = nigri.grade; self.side_effect = nigri.side_effect
    def goto(self, url):
        self.n.visits.append(url); self.url = url if 'edit_test' in url else url + '#list'
        self.values = dict(self.n.values)
    def wait_for_load_state(self, *a): pass
    def wait_for_timeout(self, *a): pass
    def has(self, sel):
        if 'edit_test' not in self.url: return False
        if sel == 'input[name="testName"]' or sel == 'select#testGradeID' or sel == 'select[name="testCompleted"]': return True
        if sel == 'input[type="submit"][value="Save!"]': return True
        for cid in self.n.rows:
            if f'testChild_{cid}_' in sel: return True
        return False
    def locator(self, sel): return Loc(self, sel)
    def click(self, sel):
        self.n.clicks.append(sel)
        if 'Save!' in sel:
            self.n.saved.append(dict(self.files))
            if not self.n.lose_files: self.n.filed.update(self.files)


class FakeNigri:
    def __init__(self, title='Shoroshim Week 12', grade='B3 ET', rows=('101', '102', '103'), cells=None, side_effect=False, lose_files=False):
        self.filed, self.lose_files = set(), lose_files
        self.values = {'input[name="testName"]': title, 'select[name="testCompleted"]': '1'}
        for cid in rows:
            self.values[f'input[name="testChild_{cid}_mark"]'] = '90'
            self.values[f'textarea[name="testChild_{cid}_markComment"]'] = ''
        self.rows, self.grade, self.cells, self.side_effect = rows, grade, cells or {}, side_effect
        self.visits, self.clicks, self.saved = [], [], []

    def playwright(self):
        nigri = self
        class Browser:
            def new_page(self): return FakePage(nigri)
            def close(self): pass
        class P:
            chromium = types.SimpleNamespace(launch=lambda **k: Browser())
        @contextmanager
        def sp(): yield P()
        return sp


def run(nigri, b=None, dry=False):
    tid, sec, name, students, dry_flag = A.validate_request(b or body(dry_run=dry), is_known_section)
    return A.attach_reports_to_mark(tid, sec, name, students, dry_run=dry_flag, sync_playwright=nigri.playwright(),
                                    login=lambda page, c: None, marks_url='https://nigri.test/marks?x=1',
                                    base_url='https://nigri.test', builtin_ids=IDS)


class Validate(unittest.TestCase):
    def bad(self, b, word):
        with self.assertRaises(A.AttachError) as e: A.validate_request(b, is_known_section)
        self.assertIn(word, str(e.exception)); self.assertIn('Nothing was changed', str(e.exception))

    def test_needs_an_existing_mark_number(self):
        for t in ('', '0', 'abc', '-5', None): self.bad(body(test_id=t), 'test_id')

    def test_refuses_marks_attendance_comments(self):
        for k, v in (('mark', 90), ('attendance', 'absent'), ('comment', 'x')):
            b = body(); b['students'][0][k] = v; self.bad(b, 'only adds PDFs')

    def test_refuses_non_pdf_and_bad_base64(self):
        b = body(); b['students'][0]['report_base64'] = base64.b64encode(b'hello').decode(); self.bad(b, 'not a PDF')
        b = body(); b['students'][0]['report_base64'] = '***'; self.bad(b, 'not readable')

    def test_unknown_class_and_duplicates(self):
        self.bad(body(class_section='B9 ET'), 'Unknown class_section')
        b = body(); b['students'].append(dict(b['students'][0])); self.bad(b, 'twice')
        self.bad(body(test_name=''), 'test_name')


class AttachOnFakeNigri(unittest.TestCase):
    def test_dry_run_saves_nothing_and_shows_the_file_boxes(self):
        n = FakeNigri()
        r = run(n, dry=True)
        self.assertTrue(r['dry_run']); self.assertFalse(r['saved'])
        self.assertEqual(r['attached'], ['Gourarie Yossi', 'Lapine Moshe'])
        self.assertEqual(n.saved, []); self.assertEqual(n.clicks, [])
        self.assertIn('Gourarie Yossi', r['file_cells'])

    def test_real_run_saves_the_pdfs_once_and_never_creates_a_mark(self):
        n = FakeNigri()
        r = run(n)
        self.assertTrue(r['saved']); self.assertEqual(r['warnings'], [])
        self.assertEqual(len(n.saved), 1)
        self.assertEqual(sorted(n.saved[0]), ['input[name="testChild_101_File1"]', 'input[name="testChild_102_File1"]'])
        self.assertEqual(n.saved[0]['input[name="testChild_101_File1"]']['buffer'], PDF)
        self.assertFalse(any('Create' in c for c in n.clicks))
        self.assertTrue(all('testID=13717' in v for v in n.visits))

    def test_wrong_mark_name_or_class_is_refused_without_saving(self):
        for n, word in ((FakeNigri(title='Chumash Week 3'), 'is called'), (FakeNigri(grade='B3 WT'), 'is for B3 WT')):
            with self.assertRaises(A.AttachError) as e: run(n)
            self.assertIn(word, str(e.exception)); self.assertEqual(n.saved, [])

    def test_a_boy_who_already_has_a_file_is_skipped_not_replaced(self):
        n = FakeNigri(cells={'input[name="testChild_101_File1"]': '<td><a href="/files/x.pdf">x.pdf</a><input type="file"></td>'})
        r = run(n)
        self.assertEqual(r['attached'], ['Lapine Moshe'])
        self.assertTrue(any('already has a file' in s for s in r['skipped']))
        self.assertNotIn('input[name="testChild_101_File1"]', n.saved[0])

    def test_any_other_change_on_the_page_stops_the_save(self):
        n = FakeNigri(side_effect=True)
        with self.assertRaises(A.AttachError) as e: run(n)
        self.assertIn('NOT saved', str(e.exception)); self.assertEqual(n.saved, [])

    def test_mark_page_that_cannot_be_opened_is_refused(self):
        n = FakeNigri(rows=())
        with self.assertRaises(A.AttachError) as e: run(n)
        self.assertEqual(e.exception.status, 404); self.assertEqual(n.saved, [])


LONG = 'B3 ET Shoroshim Week 12   SOLS Tools'   # mark #13717: Nigri kept only 'B3 ET Shoroshim Week 12   SOLS'


class NigriCutsLongNames(unittest.TestCase):
    def test_exact_30_character_cut_is_the_same_mark(self):
        n = FakeNigri(title=LONG[:30])
        r = run(n, body(test_name=LONG))
        self.assertTrue(r['saved']); self.assertEqual(r['attached'], ['Gourarie Yossi', 'Lapine Moshe'])
        self.assertEqual(r['verified'], ['Gourarie Yossi', 'Lapine Moshe']); self.assertEqual(r['warnings'], [])

    def test_cut_name_still_needs_the_same_class(self):
        n = FakeNigri(title=LONG[:30], grade='B3 WT')
        with self.assertRaises(A.AttachError) as e: run(n, body(test_name=LONG))
        self.assertIn('is for B3 WT', str(e.exception)); self.assertEqual(n.saved, [])

    def test_cut_name_with_no_readable_class_is_refused(self):
        n = FakeNigri(title=LONG[:30], grade='')
        with self.assertRaises(A.AttachError) as e: run(n, body(test_name=LONG))
        self.assertIn('class could not be read', str(e.exception)); self.assertEqual(n.saved, [])

    def test_anything_but_the_exact_first_30_characters_is_refused(self):
        for page_name in (LONG[:29], LONG[:30] + ' ', LONG[:31], 'B3 ET Shoroshim Week 13   SOLS', LONG[:30].lower()):
            n = FakeNigri(title=page_name)
            with self.assertRaises(A.AttachError, msg=repr(page_name)): run(n, body(test_name=LONG))
            self.assertEqual(n.saved, [], page_name)

    def test_a_short_name_is_never_treated_as_cut(self):
        n = FakeNigri(title='Shoroshim Week')
        with self.assertRaises(A.AttachError): run(n, body(test_name='Shoroshim Week 12'))
        self.assertEqual(n.saved, [])

    def test_a_file_that_does_not_show_after_saving_is_reported(self):
        n = FakeNigri(lose_files=True)
        r = run(n)
        self.assertEqual(r['verified'], [])
        self.assertTrue(any('no file shows yet' in w for w in r['warnings']))


class Route(unittest.TestCase):
    def post(self, b, result=None, exc=None):
        calls = []
        def fake(*a, **k):
            calls.append((a, k))
            if exc: raise exc
            return result or {'test_id': '13717', 'dry_run': k.get('dry_run'), 'saved': not k.get('dry_run'), 'attached': ['Gourarie Yossi'], 'skipped': []}
        with mock.patch('nigri_attach_reports.attach_reports_to_mark', fake), \
             mock.patch.object(server, 'nigri_authorized', lambda *a, **k: True):
            r = server.app.test_client().post('/attach-reports', json=b)
        return r, calls

    def test_route_passes_dry_run_and_never_calls_sync_marks(self):
        with mock.patch.object(server, 'run_marks_sync', side_effect=AssertionError('must never create a mark')):
            r, calls = self.post(body(dry_run=True))
        self.assertEqual(r.status_code, 200); self.assertEqual(r.get_json()['status'], 'success')
        self.assertTrue(calls[0][1]['dry_run'])

    def test_route_rejects_bad_request_before_any_browser(self):
        r, calls = self.post(body(test_id='0'))
        self.assertEqual(r.status_code, 400); self.assertEqual(calls, [])

    def test_route_reports_refusals_plainly(self):
        r, _ = self.post(body(), exc=A.AttachError('Mark #13717 in Nigri is called "X", not "Y". Nothing was changed.', 409))
        self.assertEqual(r.status_code, 409); self.assertIn('Nothing was changed', r.get_json()['detail'])

    def test_cors_allows_the_website(self):
        with mock.patch.object(server, 'nigri_authorized', lambda *a, **k: True):
            r = server.app.test_client().options('/attach-reports', headers={'Origin': 'https://sols.tools', 'Access-Control-Request-Method': 'POST'})
        self.assertIn(r.headers.get('Access-Control-Allow-Origin'), ('*', 'https://sols.tools'))


if __name__ == '__main__':
    unittest.main()
