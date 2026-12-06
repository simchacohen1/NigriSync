"""Teacher's own Nigri class IDs (read only). FAKE names, ids and passwords only. Never touches Nigri."""
import base64
import json
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['SYNC_API_KEY'] = 'test-key-123'
sys.modules.setdefault('fcntl', types.ModuleType('fcntl'))


class _Stubs(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith('__'): raise AttributeError(name)
        if name == 'SyncError': return type('SyncError', (Exception,), {})
        return lambda *a, **k: {}
for name in ('nigri_playwright', 'attendance_reader'):
    sys.modules.setdefault(name, _Stubs(name))
import nigri_course_reader as CR
import nigri_directory as D
import nigri_ids_store as IDS
import nigri_login_routes as R
import nigri_login_store as S
import app as server

PW = 'Fake-Pa55word!-never-real'
ROOT = Path(__file__).resolve().parents[1]


class ParserTests(unittest.TestCase):
    def test_clean_name_drops_emails_phones_digits_and_labels(self):
        self.assertEqual(D.clean_name('Fakeman Dovid  dovid.fake@example.test  (555) 010-0199'), 'Fakeman Dovid')
        self.assertEqual(D.clean_name('Phone: 555-010-0199 Faker Moshe'), 'Faker Moshe')
        self.assertEqual(D.clean_name('12345'), '')
        self.assertEqual(D.clean_name(None), '')
        self.assertLessEqual(len(D.clean_name('A' * 500 + ' b')), D.MAX_NAME)

    def test_rows_give_child_id_and_clean_name_only(self):
        rows = [{'name': 'attend_1001', 'link': 'Fakeman Dovid', 'cell': 'Fakeman Dovid  mom@example.test  555-010-0100'},
                {'name': 'attend_1002', 'link': '', 'cell': 'Faker Moshe | 12 Fake Street | 555-010-0101'},
                {'name': 'attend_1002', 'link': 'dup', 'cell': 'dup'},
                {'name': 'isExcused_1003', 'link': 'x', 'cell': 'x'},
                {'name': 'attend_x9', 'link': 'x', 'cell': 'x'},
                {'name': 'attend_1004', 'link': '', 'cell': '555-010-0102'}]
        boys = D.parse_attend_rows(rows)
        self.assertEqual(boys, [{'childID': '1001', 'name': 'Fakeman Dovid'}, {'childID': '1002', 'name': 'Faker Moshe'}, {'childID': '1004', 'name': ''}])
        flat = json.dumps(boys)
        for bad in ('@', '555', 'Street'):
            self.assertNotIn(bad, flat)

    def test_grade_is_text_before_dash_and_directory_counts(self):
        self.assertEqual(D.class_grade('B3 ET - Davening'), 'B3 ET')
        self.assertEqual(D.class_grade('B4 ET 1'), 'B4 ET 1')
        courses = [{'id': 10, 'name': 'B3 ET - Davening'}, {'id': 11, 'name': 'B3 ET - Morning Class 1'}, {'id': 20, 'name': 'B3 WT - Davening'}, {'id': None, 'name': 'Odd'}]
        d = D.build_directory(courses, {'B3 ET': [{'childID': '1', 'name': 'A Fake'}, {'childID': '2', 'name': 'B Fake'}], 'B3 WT': [{'childID': '2', 'name': 'B Fake'}]})
        self.assertEqual((d['classCount'], d['boyCount']), (2, 2))
        self.assertEqual([c['coursID'] for c in d['courses']], ['10', '11', '20'])
        self.assertEqual(set(d['courses'][0]), {'className', 'classGrade', 'coursID'})
        self.assertEqual(set(d['grades'][0]['boys'][0]), {'childID', 'name'})


class FakeFrame:
    def __init__(self, page, name='', has_picker=False):
        self.page, self.name, self.has_picker = page, name, has_picker
        self.url = 'https://www.nigrijewishonlineschool.com/x'

    def query_selector(self, sel):
        return True if (sel == CR.PICKER and self.has_picker) else None

    def select_option(self, sel, value=None):
        self.page.selected = str(value)

    def evaluate(self, js):
        if 'prefixes' in js:
            return {'rows': 0, 'inputs': 0, 'attendInputs': 0, 'iframes': 0, 'prefixes': {}}
        return self.page.rows.get(self.page.selected, [])


class FakePage:
    """A fake Nigri: sign-in form, then a picker and an attend frame whose rows depend on the selected course."""
    def __init__(self, accept=True):
        self.accept, self.selected, self.filled, self.signed_in = accept, None, {}, False
        self.picker = [{'id': 10, 'name': 'B3 ET - Davening'}, {'id': 11, 'name': 'B3 ET - Morning Class 1'}, {'id': 20, 'name': 'B3 WT - Davening'}]
        self.rows = {'10': [{'name': 'attend_1', 'link': 'Fakeman Dovid', 'cell': 'x mom@example.test 555-010-0100'}, {'name': 'attend_2', 'link': 'Faker Moshe', 'cell': ''}],
                     '20': [{'name': 'attend_3', 'link': 'Fakest Levi', 'cell': ''}]}
        self.frames = [FakeFrame(self, '', False), FakeFrame(self, 'attend', False)]

    def goto(self, url): pass
    def fill(self, sel, value): self.filled[sel] = value
    def click(self, sel):
        self.signed_in = self.accept
        self.frames[0].has_picker = self.signed_in
    def wait_for_load_state(self, *_): pass
    def wait_for_timeout(self, *_): pass
    def route(self, *_): pass

    def query_selector(self, sel):
        return (None if self.signed_in else True) if sel == 'input[name="password"]' else None


def run_read(page, blocked=None):
    closed = []
    launch = lambda: (page, lambda: closed.append(True))
    state = {'posted': True, 'blocked': [], 'blocked_detail': blocked or [], 'tracking_blocked': 0}
    patches = [patch.object(CR, 'wait_for_picker', lambda p: page.picker if p.signed_in else None),
               patch.object(CR, 'install_read_only_guard', lambda p, **k: state)]
    for p in patches: p.start()
    try:
        return D.read_directory('fakeuser@example.test', PW, launch), closed
    finally:
        for p in patches: p.stop()


class ReadTests(unittest.TestCase):
    def test_reads_one_course_per_grade_and_keeps_only_the_five_things(self):
        out, closed = run_read(FakePage())
        self.assertTrue(closed)
        self.assertEqual((out['classCount'], out['boyCount']), (2, 3))
        et = [g for g in out['grades'] if g['classGrade'] == 'B3 ET'][0]
        self.assertEqual(et['boys'], [{'childID': '1', 'name': 'Fakeman Dovid'}, {'childID': '2', 'name': 'Faker Moshe'}])
        flat = json.dumps(out)
        for bad in ('@', '555', PW, 'mom'):
            self.assertNotIn(bad, flat)

    def test_password_only_goes_to_the_sign_in_form_and_wrong_login_is_a_fixed_sentence(self):
        page = FakePage(accept=False)
        with self.assertRaises(D.DirectoryError) as ctx:
            run_read(page)
        self.assertNotIn(PW, str(ctx.exception))
        self.assertEqual(str(ctx.exception), 'Nigri did not accept the sign-in.')
        self.assertEqual(page.filled['input[name="password"]'], PW)

    def test_a_blocked_non_read_request_stops_the_run(self):
        with self.assertRaises(D.DirectoryError) as ctx:
            run_read(FakePage(), blocked=['POST https://x'])
        self.assertNotIn(PW, str(ctx.exception))

    def test_module_never_logs_prints_or_stores_the_password(self):
        src = (ROOT / 'nigri_directory.py').read_text(encoding='utf-8')
        code = '\n'.join(l for l in src.splitlines() if not l.strip().startswith('#'))
        self.assertNotIn('print(', code)
        self.assertNotIn('logging', code)
        self.assertNotIn('import nigri_login_store', code)
        self.assertNotIn('import nigri_ids_store', code)
        self.assertNotIn('open(', code)


class LateFramePage(FakePage):
    """The student list lives in a frame NOT named 'attend' and shows up a few moments after the class is picked (the real-Nigri 0-boys case)."""
    def __init__(self, delay=3, empty=False):
        super().__init__()
        self.delay, self.empty, self.looks = delay, empty, 0
        self.frames = [FakeFrame(self, '', False), LateFrame(self, 'studentlist')]
        self.frames[0].has_picker = False

    def click(self, sel):
        super().click(sel)


class LateFrame(FakeFrame):
    def evaluate(self, js):
        if 'SHAPE' in js or 'prefixes' in js:
            return {'rows': 5, 'inputs': 9, 'attendInputs': 0, 'iframes': 0, 'prefixes': {'x_#': 3}}
        self.page.looks += 1
        if self.page.empty or self.page.looks <= self.page.delay or self.page.selected not in self.page.rows:
            return []
        return self.page.rows[self.page.selected]


class LateStudentListTests(unittest.TestCase):
    def test_boys_are_found_in_any_frame_and_after_a_short_wait(self):
        out, _ = run_read(LateFramePage(delay=3))
        self.assertEqual(out['boyCount'], 3)

    def test_zero_boys_gives_a_masked_shape_report_without_any_student_text(self):
        diag = []
        closed = []
        page = LateFramePage(empty=True)
        state = {'posted': True, 'blocked': [], 'blocked_detail': [], 'tracking_blocked': 0}
        with patch.object(CR, 'wait_for_picker', lambda p: page.picker if p.signed_in else None), patch.object(CR, 'install_read_only_guard', lambda p, **k: state), patch.object(D, '_wait_for_boys', lambda p, **k: []):
            out = D.read_directory('u', PW, lambda: (page, lambda: closed.append(1)), diag)
        self.assertEqual(out['boyCount'], 0)
        self.assertEqual({d['class'] for d in diag}, {'B3 ET', 'B3 WT'})
        flat = json.dumps(diag)
        for bad in ('Fakeman', PW, '@'):
            self.assertNotIn(bad, flat)
        self.assertIn('attendInputs', flat)

    def test_long_child_ids_are_kept(self):
        self.assertEqual(D.parse_attend_rows([{'name': 'attend_123456789012', 'link': 'Fakeman Dovid', 'cell': ''}]), [{'childID': '123456789012', 'name': 'Fakeman Dovid'}])


KEY = 'k1:' + base64.b64encode(bytes(range(32))).decode()
T1, PUPIL = 'teacherUidOne123', 'studentUidXyz789'


def fake_verify(token):
    uid = {'tok-t1': T1, 'tok-pupil': PUPIL}.get(token)
    if uid is None: raise ValueError('bad token')
    return {'sub': uid, 'email_verified': True}


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.backend = S.MemoryBackend()
        R._store = S.NigriLoginStore(self.backend, S.load_keyring(KEY))
        R._ids_store = IDS.IdsStore(self.backend)
        R._teacher_check = lambda uid: uid == T1
        self.school = {'allowed': True, 'reason': 'ok', 'reset_at': None}
        R._school_check = lambda uid, claims: self.school
        R._hits.clear(); R._dir_hits.clear()
        self.calls = []

        def reader(u, p):
            self.calls.append((u, p))
            return D.build_directory([{'id': 10, 'name': 'B3 ET - Davening'}], {'B3 ET': [{'childID': '1', 'name': 'Fakeman Dovid'}]})
        R._directory_reader = reader
        self.patches = [patch.object(R, '_verify_token', fake_verify), patch.dict(os.environ, {'NIGRI_LOGIN_ENABLED': '1'})]
        for p in self.patches: p.start()
        self.c = server.app.test_client()

    def tearDown(self):
        for p in self.patches: p.stop()
        R._store = R._teacher_check = R._school_check = R._directory_reader = R._ids_store = None

    def post(self, token='tok-t1', **body):
        h = {'Authorization': 'Bearer ' + token} if token else {}
        return self.c.post('/nigri-directory', headers=h, json=body)

    def test_reads_classes_for_a_signed_in_teacher_and_the_password_never_comes_back(self):
        r = self.post(username='fakeuser@example.test', password=PW)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()['boyCount'], 1)
        self.assertNotIn(PW, r.get_data(as_text=True))
        self.assertEqual(self.calls, [('fakeuser@example.test', PW)])
        self.assertEqual(r.headers['Cache-Control'], 'no-store')

    def test_nothing_is_stored_by_the_read(self):
        self.post(username='fakeuser@example.test', password=PW)
        self.assertNotIn(PW, json.dumps(self.backend.data))
        self.assertEqual(self.backend.data, {})

    def test_errors_are_fixed_sentences_without_the_password(self):
        def boom(u, p): raise RuntimeError('secret ' + p)
        R._directory_reader = boom
        r = self.post(username='fakeuser@example.test', password=PW)
        self.assertEqual(r.status_code, 502)
        text = r.get_data(as_text=True)
        self.assertNotIn(PW, text); self.assertNotIn('secret', text)

        def nope(u, p): raise D.DirectoryError('Nigri did not accept the sign-in.')
        R._directory_reader = nope
        r = self.post(username='fakeuser@example.test', password=PW)
        self.assertEqual(r.get_json(), {'error': 'Nigri did not accept the sign-in.'})

    def test_needs_a_teacher_a_school_that_syncs_and_both_fields(self):
        self.assertEqual(self.post(token=None, username='u', password='p').status_code, 401)
        self.assertEqual(self.post(token='tok-pupil', username='u', password='p').status_code, 401)
        self.school = {'allowed': False, 'reason': 'school_off', 'reset_at': None}
        r = self.post(username='u', password='p')
        self.assertEqual(r.status_code, 403); self.assertEqual(self.calls, [])
        self.school = {'allowed': True, 'reason': 'ok', 'reset_at': None}
        self.assertEqual(self.post(username='u').status_code, 400)
        self.assertEqual(self.post(username='', password='p').status_code, 400)

    def test_limited_to_three_reads_per_ten_minutes(self):
        codes = [self.post(username='u', password='p').status_code for _ in range(4)]
        self.assertEqual(codes, [200, 200, 200, 429])

    def test_confirmed_ids_are_saved_with_whitelisted_fields_only(self):
        body = {'courses': [{'className': 'B3 ET - Davening', 'classGrade': 'B3 ET', 'coursID': '10', 'password': PW}],
                'boys': [{'childID': '1', 'name': 'Fakeman Dovid', 'classGrade': 'B3 ET', 'siteClass': 'et', 'siteStudentId': 'dovid_fakeman',
                          'phone': '555-010-0100', 'email': 'a@b.test'}]}
        h = {'Authorization': 'Bearer tok-t1'}
        r = self.c.put('/nigri-ids', headers=h, json=body)
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.get_json()['boyCount'], r.get_json()['matchedCount']), (1, 1))
        stored = json.dumps(self.backend.data)
        for bad in (PW, '555', 'a@b.test', 'phone', 'email', 'password'):
            self.assertNotIn(bad, stored)
        self.assertEqual(self.c.get('/nigri-ids', headers=h).get_json()['classCount'], 1)

    def test_bad_ids_are_refused(self):
        h = {'Authorization': 'Bearer tok-t1'}
        self.assertEqual(self.c.put('/nigri-ids', headers=h, json={'courses': [{'coursID': 'abc'}], 'boys': []}).status_code, 400)
        self.assertEqual(self.c.put('/nigri-ids', headers=h, json={'courses': [], 'boys': [{'childID': '../x'}]}).status_code, 400)
        self.assertEqual(self.c.put('/nigri-ids', headers=h, json={'courses': [], 'boys': [{'childID': '5', 'siteStudentId': '../../x'}]}).status_code, 400)
        self.assertEqual(self.c.put('/nigri-ids', headers=h, json=[1]).status_code, 400)

    def test_forget_removes_them(self):
        h = {'Authorization': 'Bearer tok-t1'}
        self.c.put('/nigri-ids', headers=h, json={'courses': [], 'boys': [{'childID': '1', 'name': 'A Fake'}]})
        self.c.delete('/nigri-ids', headers=h)
        self.assertFalse(self.c.get('/nigri-ids', headers=h).get_json()['saved'])


class SafetyTests(unittest.TestCase):
    def test_database_write_is_limited_to_the_ids_path(self):
        b = S.FirebaseRestBackend(database_url='https://example.test', session=object())
        for bad in ('b3Private/nigriLogins/x', 'b3Games/anything', 'b3Private/nigriIds/../x'):
            with self.assertRaises(S.LoginStoreError): b.write_path(bad, {})
            with self.assertRaises(S.LoginStoreError): b.delete_path(bad)


if __name__ == '__main__':
    unittest.main()


class CliStartsTests(unittest.TestCase):
    def test_every_python_file_compiles_and_the_hand_run_tool_imports_and_shows_help(self):
        import py_compile, subprocess
        for f in ROOT.glob('*.py'):
            py_compile.compile(str(f), doraise=True)
        import read_my_classes_cli as cli
        self.assertEqual(cli.initials('Fakeman Dovid'), 'F. D.')
        out = subprocess.run([sys.executable, str(ROOT / 'read_my_classes_cli.py'), '--help'], input='', capture_output=True, text=True, timeout=60)
        self.assertIn('Read-only check', out.stdout)
