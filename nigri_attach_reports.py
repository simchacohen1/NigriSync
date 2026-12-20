"""Add each boy's PDF report to a School Mark that ALREADY EXISTS in Nigri (for example mark #13717, sent on
18 Dec 2026 without PDFs). It can never make a second mark.

Safety rules, enforced here:
- It never clicks "Create New Mark". It only opens the existing mark's own page (by its testID) and saves THAT page.
- It refuses unless the page it opened is that mark: the page shows that testID, the mark's name matches the name the
  website sent, and the class matches (when the page shows it).
- It touches only each named boy's file upload box. Before saving it reads every boy's mark, status and comment, and
  reads them again after putting the PDFs in. If anything else changed, it stops WITHOUT saving.
- A boy whose row already shows an attached file is skipped (never replaced).
- dry_run=True does every check and fills the upload boxes, then closes the browser WITHOUT saving: nothing in Nigri
  changes. It returns what it would do, plus what each boy's file box looks like, so a person can check first.
- After a real save it opens the mark again and checks the marks, statuses and comments are still what they were.
"""
import base64
import binascii
import re

MAX_PDF_BYTES = 4 * 1024 * 1024
NIGRI_NAME_MAX = 30   # Nigri keeps only the first 30 characters of a mark's name (mark #13717, 18 Dec 2026)
MAX_STUDENTS = 60
FILE_SLOTS = ('File1', 'File2', 'File3')


class AttachError(Exception):
    def __init__(self, message, status=400, partial=None):
        super().__init__(message)
        self.status = status
        self.partial = partial or []


def validate_request(body, is_known_section):
    """Checks the website's request before any browser is started. Returns (test_id, class_section, test_name,
    students, dry_run); students = [{'name', 'student_id', 'pdf' (bytes), 'filename'}]. Raises AttachError."""
    body = body if isinstance(body, dict) else {}
    test_id = str(body.get('test_id') or '').strip()
    if not re.fullmatch(r'[1-9]\d{0,9}', test_id):
        raise AttachError('test_id must be the number of a mark that already exists in Nigri. Nothing was changed.')
    class_section = body.get('class_section')
    if not is_known_section(class_section):
        raise AttachError(f'Unknown class_section: {class_section}. Nothing was changed.')
    test_name = str(body.get('test_name') or '').strip()
    if not test_name:
        raise AttachError('test_name is required (it is checked against the mark in Nigri). Nothing was changed.')
    raw = body.get('students')
    if not isinstance(raw, list) or not raw:
        raise AttachError('students is empty. Nothing was changed.')
    if len(raw) > MAX_STUDENTS:
        raise AttachError(f'Too many students ({len(raw)}). Nothing was changed.')
    students, seen = [], set()
    for s in raw:
        s = s if isinstance(s, dict) else {}
        name = str(s.get('name') or '').strip()
        if not name:
            raise AttachError('A student has no name. Nothing was changed.')
        if name in seen:
            raise AttachError(f'{name} is listed twice. Nothing was changed.')
        seen.add(name)
        if any(k in s for k in ('mark', 'attendance', 'comment')):
            raise AttachError('This only adds PDFs: marks, attendance and comments cannot be sent here. Nothing was changed.')
        try:
            pdf = base64.b64decode(str(s.get('report_base64') or ''), validate=True)
        except (binascii.Error, ValueError):
            raise AttachError(f'The PDF for {name} is not readable. Nothing was changed.')
        if not pdf.startswith(b'%PDF'):
            raise AttachError(f'The file for {name} is not a PDF. Nothing was changed.')
        if len(pdf) > MAX_PDF_BYTES:
            raise AttachError(f'The PDF for {name} is too big. Nothing was changed.')
        filename = re.sub(r'[^A-Za-z0-9 ._-]', '', str(s.get('report_filename') or ''))[:120] or f'{name} - report.pdf'
        if not filename.lower().endswith('.pdf'):
            filename += '.pdf'
        students.append({'name': name, 'student_id': s.get('student_id'), 'pdf': pdf, 'filename': filename})
    return test_id, class_section, test_name, students, bool(body.get('dry_run'))


def _norm(s):
    return re.sub(r'\s+', ' ', str(s or '')).strip().lower()


def _row_state(page, cids):
    """Every boy's mark / status / comment on the open mark page (the things that must never change here)."""
    out = {}
    for cid in cids:
        vals = []
        for sel in (f'input[name="testChild_{cid}_mark"]', f'select[name="testChild_{cid}_markSpecialStatus"]',
                    f'textarea[name="testChild_{cid}_markComment"]'):
            loc = page.locator(sel)
            try:
                vals.append(loc.first.input_value() if loc.count() else None)
            except Exception:
                vals.append(None)
        out[str(cid)] = tuple(vals)
    return out


def _file_cell(page, cid):
    """The HTML around a boy's first upload box (shown in a dry run), and whether a file already seems attached there."""
    loc = page.locator(f'input[name="testChild_{cid}_File1"]')
    if not loc.count():
        return None, False
    try:
        html = loc.first.evaluate("el => (el.closest('td') || el.parentElement).outerHTML")
    except Exception:
        html = ''
    # An attached file in Nigri shows as a link (or an image) next to the upload box.
    has_file = bool(re.search(r'<a\s[^>]*href=|<img\s', html or '', re.I))
    return (html or '')[:1500], has_file


def attach_reports_to_mark(test_id, class_section, test_name, students, *, credentials=None, child_ids=None,
                           dry_run=False, sync_playwright=None, login=None, marks_url=None, base_url=None,
                           builtin_ids=None):
    """See the module notes. Returns {'test_id', 'dry_run', 'attached': [...], 'skipped': [...], 'file_cells': {...}}."""
    if sync_playwright is None:
        from playwright.sync_api import sync_playwright as _sp
        sync_playwright = _sp
    if login is None or marks_url is None or base_url is None or builtin_ids is None:
        import nigri_playwright as NP
        login = login or NP.login
        marks_url = marks_url or NP.MARKS_URL
        base_url = base_url or NP.NIGRI_BASE_URL
        builtin_ids = builtin_ids if builtin_ids is not None else NP.REWARDS_CHILD_IDS
    child_ids = child_ids or {}

    def cid_of(name):
        return builtin_ids.get(name) or child_ids.get(name)

    missing = [s['name'] for s in students if not cid_of(s['name'])]
    if missing:
        raise AttachError('Nigri student id missing for: ' + ', '.join(missing) + '. Nothing was changed.', 422)

    candidates = [
        f'{base_url}/main/default_os_prog.asp?section=teachers&spec=tests&action=edit_test&testID={test_id}',
        f'{base_url}/main/default_os_prog.asp?section=teachers&spec=tests&testID={test_id}',
        f'{marks_url}&testID={test_id}',
    ]
    want = [cid_of(s['name']) for s in students]
    all_cids = sorted(set(list(builtin_ids.values()) + list(child_ids.values())), key=str)
    attached, skipped, cells = [], [], {}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            login(page, credentials)
            opened = None
            for url in candidates:
                try:
                    page.goto(url)
                    page.wait_for_load_state('networkidle')
                    page.wait_for_timeout(300)
                except Exception:
                    continue
                if f'testID={test_id}' not in page.url and f'testID%3D{test_id}' not in page.url:
                    continue
                has_rows = any(page.locator(f'input[name="testChild_{c}_File1"]').count() for c in want)
                has_save = page.locator('input[type="submit"][value="Save!"]').count() > 0
                if has_rows and has_save:
                    opened = url
                    break
            if not opened:
                raise AttachError(f'Could not open mark #{test_id} in Nigri for editing (or it has none of these boys). Nothing was changed.', 404)

            # It must be THIS mark: name and class.
            name_loc = page.locator('input[name="testName"]')
            page_name = name_loc.first.input_value() if name_loc.count() else ''
            # Nigri cuts a long name to its first 30 characters. That cut name is accepted only when it is EXACTLY the first
            # 30 characters of ours, and then the class must be shown on the page and match too (checked below).
            cut_name = (len(test_name) > NIGRI_NAME_MAX and page_name == test_name[:NIGRI_NAME_MAX])
            if _norm(page_name) != _norm(test_name) and not cut_name:
                raise AttachError(f'Mark #{test_id} in Nigri is called "{page_name}", not "{test_name}". Nothing was changed.', 409)
            grade_loc = page.locator('select#testGradeID')
            grade = ''
            if grade_loc.count():
                try:
                    grade = grade_loc.first.evaluate("el => el.selectedOptions.length ? el.selectedOptions[0].textContent.trim() : ''")
                except Exception:
                    grade = ''
                if grade and _norm(grade) != _norm(class_section):
                    raise AttachError(f'Mark #{test_id} is for {grade}, not {class_section}. Nothing was changed.', 409)
            if cut_name and not grade:
                raise AttachError(f'Mark #{test_id} in Nigri is called "{page_name}" (cut short), and its class could not be read to make sure. Nothing was changed.', 409)

            before = _row_state(page, all_cids)
            completed_loc = page.locator('select[name="testCompleted"]')
            completed_before = completed_loc.first.input_value() if completed_loc.count() else None

            for s in students:
                cid = cid_of(s['name'])
                html, has_file = _file_cell(page, cid)
                cells[s['name']] = html
                if html is None:
                    skipped.append(f"{s['name']}: not on mark #{test_id}")
                    continue
                if has_file:
                    skipped.append(f"{s['name']}: already has a file (left as it is)")
                    continue
                page.locator(f'input[name="testChild_{cid}_File1"]').set_input_files(
                    {'name': s['filename'], 'mimeType': 'application/pdf', 'buffer': s['pdf']})
                attached.append(s['name'])

            after = _row_state(page, all_cids)
            completed_after = completed_loc.first.input_value() if completed_loc.count() else None
            if after != before or completed_after != completed_before:
                raise AttachError('Something other than the PDF boxes changed on the page, so it was NOT saved. Nothing was changed.', 500)

            if dry_run or not attached:
                return {'test_id': test_id, 'dry_run': bool(dry_run), 'saved': False, 'page_url': opened,
                        'attached': attached, 'skipped': skipped, 'file_cells': cells if dry_run else {}}

            page.click('input[type="submit"][value="Save!"]')
            page.wait_for_load_state('networkidle')
            page.wait_for_timeout(500)

            # Check again from a fresh load: marks, statuses and comments are what they were.
            page.goto(opened)
            page.wait_for_load_state('networkidle')
            warnings = []
            if _row_state(page, all_cids) != before:
                warnings.append('After saving, a mark, status or comment on the page looks different. Please check mark #' + test_id + ' in Nigri.')
            # Read back from Nigri: each boy just sent should now show a file in his row.
            verified, not_seen = [], []
            for name in attached:
                _, has_file = _file_cell(page, cid_of(name))
                (verified if has_file else not_seen).append(name)
            if not_seen:
                warnings.append('After saving, no file shows yet in Nigri for: ' + ', '.join(not_seen) + '. Please check mark #' + test_id + '.')
            return {'test_id': test_id, 'dry_run': False, 'saved': True, 'page_url': opened,
                    'attached': attached, 'verified': verified, 'skipped': skipped, 'warnings': warnings}
        finally:
            try:
                browser.close()
            except Exception:
                pass
