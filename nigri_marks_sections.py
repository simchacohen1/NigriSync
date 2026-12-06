"""Which Nigri classes a mark may be filed under, and which Nigri id each boy has (no browser, no network).

Why this exists: /sync-marks used to accept only "B3 ET" and "B3 WT" (MARKS_GRADE_IDS) and only the 17 B3 boys
(REWARDS_CHILD_IDS), so every other class stopped at "Unknown class_section: B5 ET". Nigri itself lists the real classes
for a teacher's own login, and the marks screen picks the class by its LABEL, so the service only has to know the class
names. The 18 names below are the Nigri classes the website links to (B2-B8 ET/WT; the Morning and Afternoon classes of
one grade are ONE Nigri class). The website keeps the same list in shared/nigri-class-sections.json and a test there fails
if the two lists ever differ (tests/test_marks_sections.py checks this copy against NIGRI_CLASS_SECTIONS below).
"""
import re

NIGRI_CLASS_SECTIONS = (
    'B2 ET', 'B2 WT', 'B3 ET', 'B3 WT', 'B4 ET 1', 'B4 ET 2', 'B4 WT', 'B5 ET', 'B5 WT',
    'B6 ET 1', 'B6 ET 2', 'B6 WT', 'B7 ET 1', 'B7 ET 2', 'B7 WT', 'B8 ET 1', 'B8 ET 2', 'B8 WT',
)
_ID = re.compile(r'\d{1,12}')


def is_known_section(class_section):
    return class_section in NIGRI_CLASS_SECTIONS


B3_SECTIONS = ('B3 ET', 'B3 WT')   # keep their old behaviour exactly: built-in boys by name, nothing read from the database


def builtin_child_ids():
    """The built-in B3 name -> childID table (an empty one if the playwright module is a test stand-in)."""
    import nigri_playwright
    ids = getattr(nigri_playwright, 'REWARDS_CHILD_IDS', None)
    return ids if isinstance(ids, dict) else {}


def student_ids_needed(class_section, students, builtin_ids):
    """True when the school's saved Nigri ids must be read: any class other than B3 ET/WT with a boy not built in."""
    return class_section not in B3_SECTIONS and any(str(s.get('name') or '') not in builtin_ids for s in students)


def resolve_child_ids(students, builtin_ids, saved_ids):
    """Nigri id for every boy sent. Built-in B3 boys keep their own id (by name). Everyone else is found by his
    site student id in the owner's saved import (saved_ids = {siteStudentId: childID}).
    Returns (child_ids {name: childID} for the boys NOT built in, missing [names with no id])."""
    child_ids, missing = {}, []
    for s in students:
        name = str(s.get('name') or '')
        if name in builtin_ids:
            continue
        child = (saved_ids or {}).get(str(s.get('student_id') or ''))
        if child is not None and _ID.fullmatch(str(child)):
            child_ids[name] = str(child)
        else:
            missing.append(name or '(no name)')
    return child_ids, missing
