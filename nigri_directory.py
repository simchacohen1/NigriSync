"""A teacher's own Nigri class IDs, read once at first sign-in (read only).

What it does: signs in to Nigri with the teacher's OWN login (typed by him, used for this one sign-in, then dropped), reads
his course picker and, for each grade he teaches, the boys on the class page, and answers with ONLY:
    Class_Name, Class_Grade, coursID, childID, student name.
Everything else on those pages (passwords, addresses, phones, emails, notes, ...) is thrown away in this file the moment it is
read and is never stored, logged or returned.

Safety rules (enforced in code, tested with fake pages only):
- The read-only guard of nigri_course_reader applies: one sign-in POST, every other request must be a plain GET.
- The password lives in function arguments only. It is never logged, stored or put in an error; errors are fixed phrases.
- Names are cleaned (emails, phone numbers and digits removed) before they leave this module.
- Nothing here saves anything: the caller decides what to keep (see nigri_ids_store.py).
"""
import re

import nigri_course_reader as R
import nigri_courses as N

MAX_BOYS_PER_GRADE = 120
MAX_GRADES = 40
MAX_NAME = 80

# Reads, for each student row of the class page, ONLY: the id out of the attendance checkbox name (attend_<childId>), the text of
# the link in the first cell and the text of the second cell. Nothing else (no inputs' values, no other cells, no notes).
ATTEND_JS = r"""() => [...document.querySelectorAll('tr')].map(tr => {
  const box = tr.querySelector('input[name^="attend_"]');
  if (!box) return null;
  const cells = [...tr.children];
  const link = cells[0] && cells[0].querySelector('a');
  return {name: box.name.slice(0, 40), link: link ? (link.textContent || '').slice(0, 200) : '', cell: cells[1] ? (cells[1].textContent || '').slice(0, 300) : ''};
}).filter(Boolean).slice(0, 400)"""

_EMAIL = re.compile(r'\S+@\S+')
_DIGITS = re.compile(r'\d')
_PHONEISH = re.compile(r'[+(]?\d[\d\s().-]{5,}\d')
# Words that sit next to a name on a class row but are not part of it.
_NOISE_WORDS = {'present', 'absent', 'late', 'excused', 'late/excused', 'phone', 'email', 'address', 'note', 'notes', 'mobile',
                'cell', 'home', 'parent', 'father', 'mother', 'tel', 'edit', 'view', 'details', 'select', 'all'}


class DirectoryError(Exception):
    """Plain-words failure. Never contains a password, a name or an id."""


def clean_name(text):
    """A student name from messy row text: emails, phone numbers, digits and obvious label words removed. '' if nothing safe is left."""
    t = str(text or '')
    t = _EMAIL.sub(' ', t)
    t = _PHONEISH.sub(' ', t)
    t = _DIGITS.sub('', t)
    t = re.sub(r'[|•·;:/\\<>@#=_*]+', ' ', t)
    words = [w for w in re.split(r'\s+', t) if w and w.lower().strip('.,:') not in _NOISE_WORDS]
    name = ' '.join(words).strip(' ,.-')
    return name[:MAX_NAME] if re.search(r'[A-Za-z֐-׿]{2}', name) else ''


def parse_attend_rows(rows):
    """[{name:'attend_123', link, cell}] -> [{childID, name}] (de-duplicated by id). The name comes from the first-cell link
    when it reads like a name, else from the second cell's first text chunk. Anything that does not give a clean name is
    returned with an empty name, so the teacher can see and fix it, never dropped silently."""
    boys, seen = [], set()
    for row in rows or []:
        m = re.fullmatch(r'attend_(\d{1,12})', str((row or {}).get('name') or ''))
        if not m or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        name = clean_name((row or {}).get('link'))
        if not name:
            first_chunk = re.split(r'\s{2,}|\n|\t|\|', str((row or {}).get('cell') or '').strip())[0]
            name = clean_name(first_chunk) or clean_name((row or {}).get('cell'))
        boys.append({'childID': m.group(1), 'name': name})
        if len(boys) >= MAX_BOYS_PER_GRADE:
            break
    return boys


def class_grade(course_name):
    """Class_Grade is the text before ' - ' of the course name ('B3 ET - Davening' -> 'B3 ET')."""
    name = str(course_name or '').strip()
    return name.split(' - ', 1)[0].strip() if ' - ' in name else name


def build_directory(courses, boys_by_grade):
    """courses: [{id, name}] from the picker. boys_by_grade: {grade: [{childID, name}]}.
    Returns the only thing that ever leaves this module: {courses:[{className, classGrade, coursID}], grades:[{classGrade, boys}],
    classCount, boyCount}. Class_Name is the course name as Nigri shows it."""
    out_courses = []
    for c in courses or []:
        if c.get('id') is None or not str(c.get('name') or '').strip():
            continue
        out_courses.append({'className': str(c['name']).strip()[:120], 'classGrade': class_grade(c['name'])[:60], 'coursID': str(c['id'])})
    grades, order = {}, []
    for c in out_courses:
        if c['classGrade'] not in grades:
            grades[c['classGrade']] = None
            order.append(c['classGrade'])
    result_grades = [{'classGrade': g, 'boys': list((boys_by_grade or {}).get(g) or [])} for g in order]
    ids = {b['childID'] for g in result_grades for b in g['boys']}
    return {'courses': out_courses, 'grades': result_grades, 'classCount': len(order), 'boyCount': len(ids)}


def _select_course(page, value):
    """Pick one course in the picker (what a teacher does by hand). Any non-GET request this causes is refused by the guard."""
    for frame in page.frames:
        try:
            if frame.query_selector(R.PICKER):
                frame.select_option(R.PICKER, value=str(value))
                return True
        except Exception:
            continue
    return False


# Shape of what is on the page, for the "0 boys" case. Counts, frame names and masked input-name prefixes only: never any text.
SHAPE_JS = r"""() => {
  const mask = s => String(s || '').replace(/\d{3,}/g, '#').slice(0, 40);
  const prefixes = {};
  for (const e of document.querySelectorAll('input[name],select[name],textarea[name]')) {
    const k = mask(e.name); prefixes[k] = (prefixes[k] || 0) + 1;
  }
  const hosts = {};
  for (const s of document.querySelectorAll('script[src]')) { try { const h = new URL(s.src, location.href).hostname; hosts[h] = (hosts[h] || 0) + 1; } catch (e) {} }
  return {textLength: ((document.body && document.body.innerText) || '').length, scriptHosts: hosts,
          dateControls: document.querySelectorAll('input[type=date],input.hasDatepicker,[class*=datepicker]').length,
          jquery: typeof window.jQuery === 'function',
          rows: document.querySelectorAll('tr').length, inputs: document.querySelectorAll('input').length,
          attendInputs: document.querySelectorAll('input[name^="attend_"]').length,
          iframes: [...document.querySelectorAll('iframe,frame')].length, prefixes: Object.fromEntries(Object.entries(prefixes).slice(0, 25))};
}"""


def _read_attend(page):
    """Boys from whichever frame holds the attendance rows (not only one named 'attend')."""
    for frame in page.frames:
        try:
            rows = frame.evaluate(ATTEND_JS)
        except Exception:
            continue
        boys = parse_attend_rows(rows)
        if boys:
            return boys
    return []


def _wait_for_boys(page, tries=12, ms=1000):
    """The class page loads its student list a moment after the picker changes: look again for up to ~12 seconds."""
    for _ in range(tries):
        boys = _read_attend(page)
        if boys:
            return boys
        try:
            page.wait_for_timeout(ms)
        except Exception:
            break
    return []


def page_shape(page):
    """Where the page keeps things, with no text from any row: frames (masked address) and counts of rows/inputs."""
    out = []
    for frame in page.frames:
        try:
            info = frame.evaluate(SHAPE_JS)
        except Exception as exc:
            info = {'note': 'could not look (%s)' % type(exc).__name__}
        info['frame'] = R.safe_address(getattr(frame, 'url', ''))
        info['name'] = str(getattr(frame, 'name', '') or '')[:30]
        out.append(info)
    return out


def read_directory(username, password, launch, diagnostics=None):
    """Sign in once with his own login and read his classes. `launch()` returns (page, close) like nigri_course_reader.

    The password is only passed to the sign-in form. It is never stored, logged or returned."""
    page, close = launch()
    try:
        state = R.install_read_only_guard(page, libs=True)
        page.goto(R.LOGIN_URL)
        page.fill('input[name="login"]', username)
        page.fill('input[name="password"]', password)
        page.click('input[name="submit"]')
        page.wait_for_load_state('networkidle')
        if page.query_selector('input[name="password"]') and not any(f.query_selector(R.PICKER) for f in page.frames):
            raise DirectoryError('Nigri did not accept the sign-in.')
        options = R.wait_for_picker(page)
        if options is None:
            link = R.pick_attendance_link(R.find_nav_links(page))
            if link is not None:
                page.goto(link['href'])
                page.wait_for_load_state('networkidle')
                options = R.wait_for_picker(page)
        if options is None:
            raise DirectoryError('Could not find your class list on Nigri after signing in.')
        courses = [c for c in options if c['id'] is not None]
        boys_by_grade = {}
        first_course = {}
        for c in courses:
            first_course.setdefault(class_grade(c['name']), c)
        for grade, c in list(first_course.items())[:MAX_GRADES]:
            if _select_course(page, c['id']):
                page.wait_for_load_state('networkidle')
                boys_by_grade[grade] = _wait_for_boys(page)
                if diagnostics is not None and not boys_by_grade[grade]:
                    diagnostics.append({'class': grade, 'openedCourse': str(c['name'])[:60], 'frames': page_shape(page), 'blocked': list(state['blocked_detail'])[:10]})
        if R.blocked_writes(state):
            raise DirectoryError('Stopped: Nigri asked for a change, which this read-only check never allows.')
        return build_directory(courses, boys_by_grade)
    finally:
        close()


def server_reader(username, password):
    """Used by the /nigri-directory route: one browser at a time, fixed error phrases only."""
    from browser_runtime import browser_slot
    try:
        with browser_slot():
            return read_directory(username, password, R.playwright_launcher(None))
    except DirectoryError:
        raise
    except ValueError as exc:      # browser_slot busy: its message is a fixed phrase without private data
        raise DirectoryError(str(exc).rstrip('.'))
    except Exception:
        raise DirectoryError('Could not read your Nigri classes right now')
    finally:
        password = None
