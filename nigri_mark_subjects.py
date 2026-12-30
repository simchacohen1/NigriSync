"""Which subjects (Nigri calls them topics) can a mark be filed under in ONE class? Read only. (B3-games #1679)

The course list in nigri_directory.py is the ATTENDANCE list; it says nothing about marks. The subjects are only on the blank
"Create New Mark" page: choosing a class there makes Nigri load that class's own subject list. This module signs in with the
teacher's own login, opens the BLANK page, chooses the class, reads the list, and closes. Every real send already does the same
steps before it goes on; this stops there.

Safety rules (enforced in code, tested with a made-up Nigri only):
- The read-only guard of nigri_course_reader applies: one sign-in POST, every other request must be a plain GET. If Nigri loads the
  subject list any other way, that request is blocked and the read FAILS. It never falls back to the list shown before a class is chosen.
- It never types in the form and never presses "Create Mark!" or "Save!".
- It reads class names and subject names only: no students, no marks. The password is never logged, stored or put in an error.
"""
import re

import nigri_course_reader as R
from nigri_topic_trace import BLANK_FORM_URL

GRADE, TOPIC = 'select#testGradeID', 'select#testTopicID'
MAX_SUBJECTS = 100


class SubjectsError(Exception):
    """Plain words. `code` is for the page. Never contains a password, a name or a full address."""
    def __init__(self, message, code='unreadable'):
        super().__init__(message)
        self.code = code


# Remembers the list that was there before the class was chosen, so an old list is never mistaken for the class's own.
WATCH_JS = """() => {
  const el = document.querySelector('select#testTopicID'), s = {el, changed: false};
  window.__fttTopics = s;
  new MutationObserver(() => { s.changed = true; }).observe(el, {childList: true, subtree: true, characterData: true});
}"""
READ_JS = """() => {
  const t = document.querySelector('select#testTopicID'), g = document.querySelector('select#testGradeID'), s = window.__fttTopics || {};
  if (!t || !g) return null;
  const chosen = g.options[g.selectedIndex];
  return {fresh: s.el !== t || s.changed === true, grade: chosen ? chosen.textContent.trim() : '',
    options: [...t.options].slice(0, 200).map(o => ({id: o.value, label: (o.textContent || '').trim()}))};
}"""


def clean_subjects(options):
    """[{id, label}] with a real number and a name, in Nigri's order. A name Nigri lists twice is left out: it could not be told apart."""
    rows = [{'id': str(o.get('id') or '').strip(), 'label': str(o.get('label') or '').strip()[:120]} for o in options or []]
    rows = [r for r in rows if re.fullmatch(r'[1-9]\d{0,8}', r['id']) and r['label']]
    names = [r['label'] for r in rows]
    return [r for r in rows if names.count(r['label']) == 1][:MAX_SUBJECTS]


def _stopped(details):
    """The blocked requests that matter: anything that is not a plain read, or a Nigri read with an action-style key."""
    return [d for d in details if not d.startswith('GET ')]


def read_subjects(username, password, class_section, launch, tries=30, ms=500):
    """`launch()` returns (page, close) like nigri_course_reader. Returns [{id, label}]."""
    page, close = launch()
    try:
        state = R.install_read_only_guard(page)
        page.goto(R.LOGIN_URL)
        page.fill('input[name="login"]', username)
        page.fill('input[name="password"]', password)
        page.click('input[name="submit"]')
        page.wait_for_load_state('networkidle')
        if page.query_selector('input[name="password"]'):
            raise SubjectsError('Nigri did not accept the sign-in.', 'login')
        page.goto(BLANK_FORM_URL)
        page.wait_for_load_state('networkidle')
        if not page.query_selector(GRADE) or not page.query_selector(TOPIC):
            raise SubjectsError('Could not find the mark page on Nigri after signing in.')
        labels = page.eval_on_selector_all(GRADE + ' option', 'els => els.map(o => (o.textContent || "").trim())')
        if class_section not in labels:
            raise SubjectsError('Your Nigri login does not have the class ' + class_section + '.', 'not_your_class')
        page.evaluate(WATCH_JS)
        before = len(state['blocked_detail'])
        page.select_option(GRADE, label=class_section)
        last = None
        for _ in range(tries):
            page.wait_for_timeout(ms)
            stopped = _stopped(state['blocked_detail'][before:])
            if stopped:
                raise SubjectsError('Nigri loads the subject list with a request this read-only check does not allow: ' + '; '.join(stopped[:3]), 'refresh_blocked')
            now = page.evaluate(READ_JS)
            subjects = clean_subjects(now['options']) if now and now['fresh'] and now['grade'] == class_section else []
            if subjects and subjects == last:   # the same twice in a row: it has finished loading
                return subjects
            last = subjects
        raise SubjectsError('Nigri did not load the subjects of ' + class_section + '.')
    finally:
        close()


def server_reader(username, password, class_section):
    """Used by GET /nigri-mark-subjects: one browser at a time, fixed sentences only."""
    from browser_runtime import browser_slot
    try:
        with browser_slot():
            return read_subjects(username, password, class_section, R.playwright_launcher(None))
    except SubjectsError as exc:
        if exc.code == 'refresh_blocked':
            raise SubjectsError('Could not read the subjects from Nigri.', exc.code) from None
        raise
    except ValueError as exc:      # browser_slot busy: a fixed phrase
        raise SubjectsError(str(exc), 'busy') from None
    except Exception:
        raise SubjectsError('Could not read the subjects from Nigri right now.') from None
    finally:
        password = None
