"""Teacher's own Nigri classes and course IDs (read only, no students) and the owner-only student id save. FAKE data only. Never touches Nigri."""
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
    def test_grade_is_text_before_dash_and_directory_counts(self):
        self.assertEqual(D.class_grade('B3 ET - Davening'), 'B3 ET')
        self.assertEqual(D.class_grade('B4 ET 1'), 'B4 ET 1')
        courses = [{'id': 10, 'name': 'B3 ET - Davening'}, {'id': 11, 'name': 'B3 ET - Morning Class 1'}, {'id': 20, 'name': 'B3 WT - Davening'}, {'id': None, 'name': 'Odd'}]
        d = D.build_directory(courses)
        self.assertEqual(d['classCount'], 2)
        self.assertEqual([c['coursID'] for c in d['courses']], ['10', '11', '20'])
        self.assertEqual(set(d['courses'][0]), {'className', 'classGrade', 'coursID'})
        self.assertEqual(d['grades'], [{'classGrade': 'B3 ET'}, {'classGrade': 'B3 WT'}])
        self.assertNotIn('boys', json.dumps(d))


class FakeFrame:
    def __init__(self, has_picker=False):
        self.has_picker = has_picker
        self.url = 'https://www.nigrijewishonlineschool.com/x'

    def query_selector(self, sel):
        return True if (sel == CR.PICKER and self.has_picker) else None

    def evaluate(self, js):
        raise AssertionError('the class reader must not read page content beyond the picker')


class FakePage:
    """A fake Nigri: sign-in form, then a picker."""
    def __init__(self, accept=True):
        self.accept, self.filled, self.signed_in = accept, {}, False
        self.picker = [{'id': 10, 'name': 'B3 ET - Davening'}, {'id': 11, 'name': 'B3 ET - Morning Class 1'}, {'id': 20, 'name': 'B3 WT - Davening'}]
        self.frames = [FakeFrame(False)]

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
               patch.object(CR, 'install_read_only_guard', lambda p: state)]
    for p in patches: p.start()
    try:
        return D.read_directory('fakeuser@example.test', PW, launch), closed
    finally:
        for p in patches: p.stop()


class ReadTests(unittest.TestCase):
    def test_reads_only_classes_and_course_ids_never_students(self):
        out, closed = run_read(FakePage())
        self.assertTrue(closed)
        self.assertEqual(out['classCount'], 2)
        self.assertEqual([c['coursID'] for c in out['courses']], ['10', '11', '20'])
        self.assertNotIn(PW, json.dumps(out))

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

    def test_module_never_logs_prints_stores_or_reads_students(self):
        src = (ROOT / 'nigri_directory.py').read_text(encoding='utf-8')
        code = '\n'.join(l for l in src.splitlines() if not l.strip().startswith('#'))
        for bad in ('print(', 'logging', 'import nigri_login_store', 'import nigri_ids_store', 'open(', 'attend_', 'query_selector_all', 'inner_text', 'text_content'):
            self.assertNotIn(bad, code, bad)


KEY = 'k1:' + base64.b64encode(bytes(range(32))).decode()
T1, PUPIL, OWNER = 'teacherUidOne123', 'studentUidXyz789', 'ownerUidAbc456'


def fake_verify(token):
    claims = {'tok-t1': {'sub': T1, 'email': 'teacher@example.test', 'email_verified': True},
              'tok-pupil': {'sub': PUPIL, 'email_verified': True},
              'tok-owner': {'sub': OWNER, 'email': 'owner@example.test', 'email_verified': True},
              'tok-fake-owner': {'sub': T1, 'email': 'owner@example.test', 'email_verified': False}}.get(token)
    if claims is None: raise ValueError('bad token')
    return claims


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.backend = S.MemoryBackend()
        R._store = S.NigriLoginStore(self.backend, S.load_keyring(KEY))
        R._ids_store = IDS.IdsStore(self.backend)
        R._student_ids_store = IDS.StudentIdsStore(self.backend)
        R._teacher_check = lambda uid: uid == T1
        self.school = {'allowed': True, 'reason': 'ok', 'reset_at': None}
        R._school_check = lambda uid, claims: self.school
        R._hits.clear(); R._dir_hits.clear()
        self.calls = []

        def reader(u, p):
            self.calls.append((u, p))
            return D.build_directory([{'id': 10, 'name': 'B3 ET - Davening'}])
        R._directory_reader = reader
        self.patches = [patch.object(R, '_verify_token', fake_verify),
                        patch.dict(os.environ, {'NIGRI_LOGIN_ENABLED': '1', 'NIGRI_OWNER_EMAIL': 'owner@example.test'})]
        for p in self.patches: p.start()
        self.c = server.app.test_client()

    def tearDown(self):
        for p in self.patches: p.stop()
        R._store = R._teacher_check = R._school_check = R._directory_reader = R._ids_store = R._student_ids_store = None

    def post(self, token='tok-t1', **body):
        h = {'Authorization': 'Bearer ' + token} if token else {}
        return self.c.post('/nigri-directory', headers=h, json=body)

    def test_reads_classes_for_a_signed_in_teacher_and_the_password_never_comes_back(self):
        r = self.post(username='fakeuser@example.test', password=PW)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()['classCount'], 1)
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

    def test_confirmed_classes_are_saved_with_whitelisted_fields_only(self):
        body = {'courses': [{'className': 'B3 ET - Davening', 'classGrade': 'B3 ET', 'coursID': '10', 'password': PW}],
                'siteClasses': {'B3 ET': 'et'},
                'boys': [{'childID': '1', 'name': 'Fakeman Dovid'}], 'phone': '555-010-0100', 'email': 'a@b.test'}
        h = {'Authorization': 'Bearer tok-t1'}
        r = self.c.put('/nigri-ids', headers=h, json=body)
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.get_json()['classCount'], r.get_json()['matchedClassCount']), (1, 1))
        stored = json.dumps(self.backend.data)
        for bad in (PW, '555', 'a@b.test', 'phone', 'email', 'password', 'Fakeman', 'childID'):
            self.assertNotIn(bad, stored)
        self.assertEqual(self.c.get('/nigri-ids', headers=h).get_json()['classCount'], 1)

    def test_bad_class_data_is_refused(self):
        h = {'Authorization': 'Bearer tok-t1'}
        self.assertEqual(self.c.put('/nigri-ids', headers=h, json={'courses': [{'coursID': 'abc'}]}).status_code, 400)
        self.assertEqual(self.c.put('/nigri-ids', headers=h, json={'courses': [], 'siteClasses': {'B3': '../../x'}}).status_code, 400)
        self.assertEqual(self.c.put('/nigri-ids', headers=h, json=[1]).status_code, 400)

    def test_forget_removes_them(self):
        h = {'Authorization': 'Bearer tok-t1'}
        self.c.put('/nigri-ids', headers=h, json={'courses': []})
        self.c.delete('/nigri-ids', headers=h)
        self.assertFalse(self.c.get('/nigri-ids', headers=h).get_json()['saved'])

    # ---- the owner's student id import ----
    def test_student_ids_are_owner_only(self):
        ids = {'ids': {'dovid_fakeman': '5001'}}
        for token in ('tok-t1', 'tok-fake-owner'):   # a teacher, and someone whose owner email is not verified
            h = {'Authorization': 'Bearer ' + token}
            self.assertIn(self.c.put('/nigri-student-ids', headers=h, json=ids).status_code, (401, 403), token)
            self.assertIn(self.c.get('/nigri-student-ids', headers=h).status_code, (401, 403), token)
        self.assertEqual(self.c.put('/nigri-student-ids', json=ids).status_code, 401)
        self.assertEqual(self.backend.data, {})

    def test_owner_saves_only_child_ids_and_can_read_them_back(self):
        h = {'Authorization': 'Bearer tok-owner'}
        body = {'ids': {'dovid_fakeman': '5001', 'moshe_faker': '5002'}, 'names': ['Fakeman Dovid'], 'LastName': 'Fakeman', 'childGrades': 'B3 ET'}
        r = self.c.put('/nigri-student-ids', headers=h, json=body)
        self.assertEqual((r.status_code, r.get_json()['count']), (200, 2))
        stored = json.dumps(self.backend.data)
        for bad in ('Fakeman', 'Dovid', 'B3 ET', 'childGrades', 'names'):
            self.assertNotIn(bad, stored)
        back = self.c.get('/nigri-student-ids', headers=h).get_json()
        self.assertEqual(back['ids'], {'dovid_fakeman': '5001', 'moshe_faker': '5002'})

    def test_bad_student_ids_are_refused(self):
        h = {'Authorization': 'Bearer tok-owner'}
        for bad in ({'ids': {'a': 'abc'}}, {'ids': {'../x': '5'}}, {'ids': {'a': '5', 'b': '5'}}, {'ids': [1]}, {}, {'ids': {'a' * 101: '5'}}):
            self.assertEqual(self.c.put('/nigri-student-ids', headers=h, json=bad).status_code, 400, bad)
        self.assertEqual(self.backend.data, {})


class SafetyTests(unittest.TestCase):
    def test_database_write_is_limited_to_the_ids_paths(self):
        b = S.FirebaseRestBackend(database_url='https://example.test', session=object())
        for bad in ('b3Private/nigriLogins/x', 'b3Games/anything', 'b3Private/nigriIds/../x', 'b3Private/nigriStudentIds/other', 'b3Private/nigriStudentIds/main/x'):
            with self.assertRaises(S.LoginStoreError): b.write_path(bad, {})
            with self.assertRaises(S.LoginStoreError): b.delete_path(bad)


class CliStartsTests(unittest.TestCase):
    def test_every_python_file_compiles_and_the_hand_run_tool_shows_help(self):
        import py_compile, subprocess
        for f in ROOT.glob('*.py'):
            py_compile.compile(str(f), doraise=True)
        out = subprocess.run([sys.executable, str(ROOT / 'read_my_classes_cli.py'), '--help'], input='', capture_output=True, text=True, timeout=60)
        self.assertIn('Read-only check', out.stdout)


if __name__ == '__main__':
    unittest.main()
