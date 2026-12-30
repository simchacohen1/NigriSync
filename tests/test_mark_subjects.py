"""The subjects of one Nigri class (read only). A made-up Nigri, made-up teachers and passwords; the real Nigri is never contacted.
The Chromium tests run in CI (MARK_SUBJECTS_BROWSER=1), with every request answered inside the test."""
import base64
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['SYNC_API_KEY'] = 'test-key-123'
try: import fcntl  # noqa: F401
except ImportError: sys.modules['fcntl'] = types.ModuleType('fcntl')
import nigri_course_reader as CR
import nigri_login_routes as R
import nigri_login_store as S
import nigri_mark_subjects as M
import nigri_playwright as NP
import app as server

KEY = 'k1:' + base64.b64encode(bytes(range(32))).decode()
T1, T2 = 'teacherUidOne123', 'teacherUidTwo456'
PW = 'Fake-Pa55word!-never-real'
B7 = [{'id': '801', 'label': 'Gemara'}, {'id': '10', 'label': 'Chumash'}]


class Routes(unittest.TestCase):
    def setUp(self):
        R._store = S.NigriLoginStore(S.MemoryBackend(), S.load_keyring(KEY))
        R._store.save(T1, 'teacher.one@example.test', PW)
        R._teacher_check = lambda uid: uid in (T1, T2)
        self.school = {'allowed': True, 'reason': 'ok', 'reset_at': None}
        R._school_check = lambda uid, claims: self.school
        self.reads = []
        def reader(username, password, section):
            self.reads.append((username, section))
            if section == 'B6 WT': raise M.SubjectsError('Your Nigri login does not have the class B6 WT.', 'not_your_class')
            if section == 'B8 WT': raise RuntimeError('boom ' + password)
            return B7
        R._subjects_reader = reader
        R._hits.clear(); R._subjects_hits.clear(); R._subjects_cache.clear()
        def verify(token):
            return {'tok-1': {'sub': T1}, 'tok-2': {'sub': T2}, 'tok-pupil': {'sub': 'pupil'}, 'tok-owner': {'sub': 'own', 'email': 'fict.owner@example.test', 'email_verified': True}}.get(token)
        self.patches = [patch.object(R, '_verify_token', verify), patch.object(R.A, 'is_owner', lambda claims, email: claims.get('sub') == 'own'),
                        patch.dict(os.environ, {'NIGRI_LOGIN_ENABLED': '1', 'NIGRI_MARK_SUBJECTS': '1', 'NIGRI_USERNAME': 'service-account', 'NIGRI_PASSWORD': PW})]
        for p in self.patches: p.start()
        self.c = server.app.test_client()

    def tearDown(self):
        for p in self.patches: p.stop()
        R._store = R._teacher_check = R._school_check = R._subjects_reader = None

    def get(self, section='B7 ET 1', token='tok-1', **h):
        return self.c.get('/nigri-mark-subjects', query_string={'class_section': section}, headers=dict({'Authorization': 'Bearer ' + token} if token else {}, **h))

    def test_off_by_default(self):
        with patch.dict(os.environ, {'NIGRI_MARK_SUBJECTS': '0'}):
            r = self.get()
        self.assertEqual((r.status_code, r.get_json()['code'], self.reads), (404, 'subjects_off', []))

    def test_his_own_login_is_used_and_the_answer_holds_subjects_only(self):
        r = self.get()
        self.assertEqual((r.status_code, r.get_json()), (200, {'class_section': 'B7 ET 1', 'subjects': B7}))
        self.assertEqual(self.reads, [('teacher.one@example.test', 'B7 ET 1')])
        self.get()
        self.assertEqual(len(self.reads), 1, 'kept for a while')
        self.assertEqual(self.get(token='tok-owner').status_code, 200)
        self.assertEqual(self.reads[-1][0], 'service-account')

    def test_nobody_else(self):
        self.assertEqual(self.get(token=None).status_code, 401)
        self.assertEqual(self.get(token='tok-pupil').status_code, 401)
        self.assertEqual(self.c.get('/nigri-mark-subjects?class_section=B7 ET 1', headers={'X-Sync-Key': 'test-key-123'}).status_code, 401)
        r = self.get(token='tok-2')   # has no login of his own: never someone else's list or the service's account
        self.assertEqual((r.status_code, r.get_json()['code']), (409, 'no_login'))
        self.school = {'allowed': False, 'reason': 'school_off'}
        self.assertEqual(self.get().status_code, 403)
        self.assertEqual(self.reads, [])

    def test_class_not_his_unknown_class_and_failures_are_plain(self):
        r = self.get('B6 WT'); self.assertEqual((r.status_code, r.get_json()['code']), (403, 'not_your_class'))
        r = self.get('B9 ET'); self.assertEqual((r.status_code, r.get_json()['code']), (400, 'unknown_class'))
        r = self.get('B8 WT'); self.assertEqual(r.status_code, 502); self.assertNotIn(PW, r.get_data(as_text=True))
        self.assertEqual(R._subjects_cache, {}, 'a failure is never kept')

    def test_limit(self):
        codes = [self.get('B8 WT').status_code for _ in range(10)]
        self.assertEqual(codes, [502] * 8 + [429] * 2)

    def test_site_may_call_it(self):
        r = self.get(Origin='https://sols.tools'); self.assertEqual(r.headers.get('Access-Control-Allow-Origin'), 'https://sols.tools')
        self.assertIsNone(self.get(Origin='https://evil.example').headers.get('Access-Control-Allow-Origin'))

    def test_sync_marks_passes_the_number_only_when_given_and_refuses_a_bad_one(self):
        calls, body = [], {'class_section': 'B3 ET', 'topic': 'Chumash', 'test_name': 'x', 'students': [{'name': next(iter(NP.REWARDS_CHILD_IDS))}]}
        from contextlib import contextmanager
        @contextmanager
        def slot(): yield
        with patch.object(server, 'run_marks_sync', lambda **k: calls.append(k) or {'test_id': '1', 'results': []}), patch.object(server, 'nigri_authorized', lambda *a, **k: True), \
             patch('browser_runtime.browser_slot', slot):
            self.assertEqual(self.c.post('/sync-marks', json=body).status_code, 200)
            self.assertEqual(self.c.post('/sync-marks', json=dict(body, topic_id='10')).status_code, 200)
            self.assertEqual(self.c.post('/sync-marks', json=dict(body, topic_id='10 or 1')).status_code, 400)
        self.assertEqual(['topic_id' in c for c in calls], [False, True]); self.assertEqual(calls[1]['topic_id'], '10')


class Clean(unittest.TestCase):
    def test_only_real_and_distinct_subjects(self):
        self.assertEqual(M.clean_subjects([{'id': '', 'label': 'Choose'}, {'id': '0', 'label': 'All'}, {'id': '5', 'label': ' Tanya '}, {'id': '6', 'label': 'Twice'}, {'id': '7', 'label': 'Twice'}, {'id': 'x', 'label': 'Bad'}, {'id': '8', 'label': ''}]),
                         [{'id': '5', 'label': 'Tanya'}])


class SourceRules(unittest.TestCase):
    def test_the_reader_never_types_in_the_form_or_presses_its_buttons(self):
        import ast, re
        tree = ast.parse((Path(__file__).resolve().parents[1] / 'nigri_mark_subjects.py').read_text(encoding='utf-8'))
        for n in ast.walk(tree):   # the explanations may name the buttons; the code may not
            if isinstance(getattr(n, 'body', None), list) and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant): n.body[0].value.value = ''
        code = ast.unparse(tree)
        self.assertEqual(len(re.findall(r'\.click\(', code)), 1); self.assertEqual(len(re.findall(r'\.fill\(', code)), 2); self.assertEqual(len(re.findall(r'select_option\(', code)), 1)
        for banned in ('Create Mark', 'Save!', '.check(', '.press(', '.submit(', 'set_input_files', 'dispatchEvent', 'fetch('): self.assertNotIn(banned, code)


LOGIN = '<form method="post" action="?section=teachers&subSection=&login=1&pagesreturn=x"><input name="login"><input name="password" type="password"><input type="submit" name="submit" value="Go"></form>'
def blank(refresh):
    return ('<select id="testGradeID" name="testGradeID" onchange="refresh(this.value)"><option value="">Choose</option><option value="22590">B3 ET</option><option value="30">B7 ET 1</option></select>'
            '<span id="box"><select id="testTopicID" name="testTopicID"><option value="">Choose</option><option value="142">Shoroshim</option><option value="10">Chumash</option></select></span>'
            '<input name="testName"><input type="submit" value="Create Mark!"><script>function refresh(g){' + refresh + '}</script>')
AJAX = "fetch('?section=teachers&list=topics&grade='+g%s).then(r=>r.text()).then(t=>{document.getElementById('box').innerHTML=t})"


@unittest.skipUnless(os.environ.get('MARK_SUBJECTS_BROWSER') == '1', 'needs Chromium: runs in CI')
class RealBrowser(unittest.TestCase):
    def launcher(self, refresh, accept=True):
        from playwright.sync_api import sync_playwright
        self.sent = []
        def answer(route):
            req = route.request
            self.sent.append((req.method, req.url))
            if req.method == 'POST' and 'login=1' in req.url: html = 'Welcome' if accept else LOGIN
            elif 'spec=tests' in req.url: html = blank(refresh)
            elif 'list=topics' in req.url: html = '<select id="testTopicID" name="testTopicID"><option value="">Choose</option><option value="801">Gemara</option><option value="10">Chumash</option></select>'
            else: html = LOGIN
            route.fulfill(status=200, content_type='text/html', body=html)

        class Route:   # what the guard allows is answered here, never by the internet
            def __init__(self, route): self.route, self.request = route, route.request
            def continue_(self): answer(self.route)
            def abort(self): self.route.abort()

        class Page:
            def __init__(self, page): self._page = page
            def __getattr__(self, name): return getattr(self._page, name)
            def route(self, pattern, handler): self._page.route(pattern, lambda route: handler(Route(route)))

        def launch():
            pw = sync_playwright().start(); browser = pw.chromium.launch()
            def close(): browser.close(); pw.stop()
            return Page(browser.new_page()), close
        return launch

    def read(self, refresh, section='B7 ET 1', **kw):
        return M.read_subjects('u', PW, section, self.launcher(refresh, **kw), tries=8, ms=250)

    def test_reads_the_class_list_not_the_first_one_and_only_the_sign_in_is_posted(self):
        self.assertEqual(self.read(AJAX % ''), [{'id': '801', 'label': 'Gemara'}, {'id': '10', 'label': 'Chumash'}])
        self.assertEqual([m for m, _ in self.sent if m != 'GET'], ['POST'])

    def test_a_list_loaded_by_post_or_not_at_all_fails_and_never_gives_the_old_list(self):
        with self.assertRaises(M.SubjectsError) as cm: self.read(AJAX % ",{method:'POST'}")
        self.assertEqual(cm.exception.code, 'refresh_blocked')
        self.assertEqual(sum(m == 'POST' for m, _ in self.sent), 1, 'only the sign-in went out')
        self.assertNotIn('30', str(cm.exception).split('grade=')[1][:8], 'values are hidden')
        with self.assertRaises(M.SubjectsError) as cm: self.read('')
        self.assertEqual(cm.exception.code, 'unreadable')

    def test_class_not_his_and_refused_sign_in(self):
        with self.assertRaises(M.SubjectsError) as cm: self.read(AJAX % '', section='B6 WT')
        self.assertEqual(cm.exception.code, 'not_your_class')
        with self.assertRaises(M.SubjectsError) as cm: self.read(AJAX % '', accept=False)
        self.assertEqual(cm.exception.code, 'login')

    def test_a_send_needs_number_and_name_to_match(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(); page = browser.new_page()
            page.set_content(blank(''))
            NP.select_topic_exact(page, 'B7 ET 1', 'Chumash', '10', timeout_ms=1500, poll_ms=100)
            self.assertEqual(page.input_value('select#testTopicID'), '10')
            for name, number in (('Chumash', '142'), ('Gemara', '10'), ('Gemara', '801')):
                with self.assertRaises(RuntimeError): NP.select_topic_exact(page, 'B7 ET 1', name, number, timeout_ms=600, poll_ms=100)
            browser.close()


if __name__ == '__main__': unittest.main()
