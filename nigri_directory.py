"""A teacher's own Nigri classes and course IDs, read once at first sign-in (read only).

What it does: signs in to Nigri with the teacher's OWN login (typed by him, used for this one sign-in, then dropped), reads
his course picker, and answers with ONLY:
    Class_Name, Class_Grade, coursID.
It does NOT read students. Student ids (childID) come from the owner's own export, imported in admin (nigri_student_ids_store.py).
Everything else on those pages is never read, stored, logged or returned.

Safety rules (enforced in code, tested with fake pages only):
- The read-only guard of nigri_course_reader applies: one sign-in POST, every other request must be a plain GET.
- The password lives in function arguments only. It is never logged, stored or put in an error; errors are fixed phrases.
- Nothing here saves anything: the caller decides what to keep (see nigri_ids_store.py).
"""
import nigri_course_reader as R

MAX_GRADES = 40


class DirectoryError(Exception):
    """Plain-words failure. Never contains a password, a name or an id."""


def class_grade(course_name):
    """Class_Grade is the text before ' - ' of the course name ('B3 ET - Davening' -> 'B3 ET')."""
    name = str(course_name or '').strip()
    return name.split(' - ', 1)[0].strip() if ' - ' in name else name


def build_directory(courses):
    """courses: [{id, name}] from the picker. Returns the only thing that ever leaves this module:
    {courses:[{className, classGrade, coursID}], grades:[{classGrade}], classCount}. Class_Name is the course name as Nigri shows it."""
    out_courses = []
    for c in courses or []:
        if c.get('id') is None or not str(c.get('name') or '').strip():
            continue
        out_courses.append({'className': str(c['name']).strip()[:120], 'classGrade': class_grade(c['name'])[:60], 'coursID': str(c['id'])})
    order = []
    for c in out_courses:
        if c['classGrade'] not in order:
            order.append(c['classGrade'])
    return {'courses': out_courses[:MAX_GRADES * 12], 'grades': [{'classGrade': g} for g in order[:MAX_GRADES]], 'classCount': len(order)}


def read_directory(username, password, launch):
    """Sign in once with his own login and read his classes. `launch()` returns (page, close) like nigri_course_reader.

    The password is only passed to the sign-in form. It is never stored, logged or returned."""
    page, close = launch()
    try:
        state = R.install_read_only_guard(page)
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
        if R.blocked_writes(state):
            raise DirectoryError('Stopped: Nigri asked for a change, which this read-only check never allows.')
        return build_directory([c for c in options if c['id'] is not None])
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
