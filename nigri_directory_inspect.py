"""Read-only LAYOUT inspector for Nigri's class and student pages (owner's "Link classes to Nigri" project).

Why it exists: before the server can list Nigri's classes and the boys in each, someone has to see how those pages are
built. This tool reports the BUILD of the pages and never the content of a student:
- It uses the same guard as nigri_course_reader: the only request that is not a plain GET is the one sign-in POST;
  anything else (a save, a submit, an action-style address) is aborted and reported.
- It never prints or saves a student's name, attendance, mark, comment or any text from a student row. For the rows it
  reports only the SHAPE: tag names, CSS class names, how many words and characters a cell holds, and whether a cell
  holds an input or a link. Long digit runs in ids are masked.
- It prints the NAMES of classes/courses (dropdown options of select#selNewCours and select#testGradeID: "B3 ET - Morning
  Class 1", "B3 ET"). Those are class names, not people.
- It never prints the password, and never saves, submits or changes anything on Nigri.
Run it with read_directory_cli.py.
"""
import re

import nigri_course_reader as R

MARKS_URL = R.NIGRI_BASE_URL + '/main/default_os_prog.asp?section=teachers&subSection=tests&side=1'
GRADE_PICKER = 'select#testGradeID'
MAX_GROUPS = 3          # at most this many classes are opened (one course each)
MAX_SAMPLE_ROWS = 3

# Shape of the student rows in a frame. Never returns text from a row.
ROWS_JS = r"""() => {
  const cap = (v, n) => (v == null ? null : String(v).slice(0, n));
  const mask = s => (typeof s === 'string' ? s.replace(/\d{3,}/g, '#') : s);
  const idInputs = [...document.querySelectorAll('input[name]')].filter(e => /^attend_\d+$/.test(e.name || ''));
  const prefixes = {};
  for (const e of document.querySelectorAll('input[name],select[name],textarea[name]')) {
    const m = /^([A-Za-z_]+?)_?\d{3,}$/.exec(e.name || '');
    if (m) prefixes[m[1]] = (prefixes[m[1]] || 0) + 1;
  }
  const sample = idInputs.slice(0, 3).map(box => {
    const row = box.closest('tr') || box.closest('li') || box.closest('div') || box.parentElement;
    if (!row) return null;
    const cells = [...row.children].slice(0, 14).map(c => {
      const text = (c.textContent || '').trim();
      return {
        tag: c.tagName.toLowerCase(), cls: mask(cap(c.className, 50)), id: mask(cap(c.id, 40)),
        chars: Math.min(text.length, 200), words: text ? text.split(/\s+/).filter(Boolean).length : 0,
        hasInput: !!c.querySelector('input,select,textarea'), hasLink: !!c.querySelector('a'),
      };
    });
    return {
      tag: row.tagName.toLowerCase(), cls: mask(cap(row.className, 60)), id: mask(cap(row.id, 40)),
      attributeNames: [...row.attributes].map(a => mask(a.name)).slice(0, 12), cells,
      inputNamesInRow: [...row.querySelectorAll('input[name],select[name],textarea[name]')].slice(0, 12).map(e => mask(e.name)),
    };
  }).filter(Boolean);
  return {idInputCount: idInputs.length, namePrefixes: prefixes, sample};
}"""

# Dropdown options (class/course names and numeric values) for ONE named select.
OPTIONS_JS = r"""(sel) => {
  const el = document.querySelector(sel);
  if (!el) return null;
  return [...el.options].slice(0, 80).map(o => ({value: String(o.value).slice(0, 20), name: (o.textContent || '').trim().slice(0, 60)}));
}"""

# Is there a "Create New Mark" control, and where would it go? (Address only; never clicked here.)
CREATE_LINK_JS = r"""() => [...document.querySelectorAll('a,button,input[type=button],input[type=submit]')]
  .filter(e => /create new mark/i.test((e.textContent || e.value || '').trim()))
  .slice(0, 3).map(e => ({tag: e.tagName.toLowerCase(), href: e.href || null, onclick: !!e.getAttribute('onclick')}))"""


def group_name(course_name):
    """'B3 ET - Morning Class 1' -> 'B3 ET'. A course with no ' - ' is its own group."""
    return re.split(r'\s+-\s+', str(course_name or '').strip(), maxsplit=1)[0].strip()


def pick_one_course_per_group(options, limit=MAX_GROUPS):
    """First course of each group (class), in picker order, shared rooms skipped. [(group, {value,name})]"""
    seen, picked = set(), []
    for opt in options or []:
        name = str(opt.get('name') or '')
        value = str(opt.get('value') or '')
        if not name or not value or not re.fullmatch(r'\d{1,12}', value):
            continue
        if R.N.is_shared_room(name):
            continue
        group = group_name(name)
        if group in seen:
            continue
        seen.add(group)
        picked.append((group, opt))
        if len(picked) >= limit:
            break
    return picked


def summarize_rows(info):
    """Keep only the shape. Anything unexpected is dropped, so a change to ROWS_JS cannot leak text by accident."""
    if not isinstance(info, dict):
        return {'idInputCount': 0, 'namePrefixes': {}, 'sample': []}
    allowed_cell = ('tag', 'cls', 'id', 'chars', 'words', 'hasInput', 'hasLink')
    sample = []
    for row in (info.get('sample') or [])[:MAX_SAMPLE_ROWS]:
        sample.append({
            'tag': row.get('tag'), 'cls': row.get('cls'), 'id': row.get('id'),
            'attributeNames': list(row.get('attributeNames') or [])[:12],
            'inputNamesInRow': list(row.get('inputNamesInRow') or [])[:12],
            'cells': [{k: c.get(k) for k in allowed_cell} for c in (row.get('cells') or [])[:14]],
        })
    prefixes = {str(k)[:30]: int(v) for k, v in (info.get('namePrefixes') or {}).items() if isinstance(v, int)}
    return {'idInputCount': int(info.get('idInputCount') or 0), 'namePrefixes': prefixes, 'sample': sample}


def inspect_rows_in_frames(page):
    """Row shape for every frame that holds attendance inputs. Errors become a note, never a crash."""
    found = []
    for frame in page.frames:
        try:
            info = frame.evaluate(ROWS_JS)
        except Exception as exc:
            found.append({'frame': R.safe_address(getattr(frame, 'url', '')), 'note': 'could not inspect (%s)' % type(exc).__name__})
            continue
        if info and info.get('idInputCount'):
            found.append({'frame': R.safe_address(getattr(frame, 'url', '')), 'frameName': getattr(frame, 'name', '') or None,
                          'rows': summarize_rows(info)})
    return found


def read_options(page, selector):
    for frame in page.frames:
        try:
            options = frame.evaluate(OPTIONS_JS, selector)
        except Exception:
            continue
        if options is not None:
            return options
    return None


def select_course(page, value):
    """Choose one course in the attendance picker (the page's own way of switching class). Guard still applies."""
    for frame in page.frames:
        try:
            if frame.query_selector(R.PICKER):
                frame.select_option(R.PICKER, value=value)
                page.wait_for_load_state('networkidle')
                page.wait_for_timeout(1500)
                return True
        except Exception:
            continue
    return False


def login_and_inspect_directory(username, password, launch):
    """Sign in once, then report the layout of the class picker, one student list per class, and the marks page."""
    page, close = launch()
    try:
        state = R.install_read_only_guard(page)
        page.goto(R.LOGIN_URL)
        page.fill('input[name="login"]', username)
        page.fill('input[name="password"]', password)
        page.click('input[name="submit"]')
        page.wait_for_load_state('networkidle')
        page.wait_for_timeout(1500)
        structure = R.inspect_page(page)
        verdict, sentence = R.sign_in_verdict(state['posted'], R.blocked_writes(state), structure)
        result = {'signIn': verdict, 'signInDetail': sentence, 'steps': [], 'courses': None, 'classes': [], 'marksPage': None}
        if verdict != 'SUCCEEDED':
            result['blockedRequests'] = state['blocked_detail']
            return result

        # 1. The course picker (Attendance page), as the existing course reader finds it.
        picker = R.read_picker_options(page)
        if picker is None:
            link = R.pick_attendance_link(R.find_nav_links(page))
            if link is not None:
                result['steps'].append('Followed the "Attendance" menu link (plain page read): ' + link['address'])
                page.goto(link['href'])
                page.wait_for_load_state('networkidle')
                picker = R.wait_for_picker(page)
            else:
                result['steps'].append('No "Attendance" menu link was found, so no student list was inspected.')
        if picker is not None:
            result['courses'] = _as_dicts(picker)
            # 2. One course per class: switch to it and look at the SHAPE of the student rows.
            for group, opt in pick_one_course_per_group(result['courses']):
                if select_course(page, opt['value']):
                    result['classes'].append({'class': group, 'openedCourse': opt['name'], 'frames': inspect_rows_in_frames(page)})
                else:
                    result['classes'].append({'class': group, 'openedCourse': opt['name'], 'note': 'could not switch to this course'})

        # 3. The marks page: the "Create New Mark" control and, if it is on the page, the grade dropdown.
        try:
            page.goto(MARKS_URL)
            page.wait_for_load_state('networkidle')
            page.wait_for_timeout(1500)
            create = []
            for frame in page.frames:
                try:
                    for c in frame.evaluate(CREATE_LINK_JS) or []:
                        href = c.get('href')
                        create.append({'tag': c.get('tag'), 'address': R.safe_address(href) if href else None,
                                       'blockedByGuard': bool(href and R.is_risky_get(href)), 'hasOnclick': c.get('onclick')})
                except Exception:
                    continue
            grades = read_options(page, GRADE_PICKER)
            result['marksPage'] = {'pages': R.inspect_page(page), 'createNewMark': create,
                                   'gradePickerOnPage': grades is not None, 'grades': grades}
        except Exception as exc:
            result['marksPage'] = {'note': 'could not read the marks page (%s)' % type(exc).__name__}
        result['blockedRequests'] = state['blocked_detail']
        result['blockedWrites'] = R.blocked_writes(state)
        return result
    finally:
        close()


def _as_dicts(picker):
    """read_picker_options returns parsed options; accept dicts or (value, name) pairs."""
    out = []
    for o in picker:
        if isinstance(o, dict):
            out.append({'value': str(o.get('value') or o.get('id') or ''), 'name': str(o.get('name') or o.get('label') or '')})
        elif isinstance(o, (tuple, list)) and len(o) >= 2:
            out.append({'value': str(o[0]), 'name': str(o[1])})
    return out
