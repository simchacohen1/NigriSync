"""Nigri IDs kept by the service (server only, like nigriLogins; the database rules are untouched).

1. A teacher's confirmed classes: b3Private/nigriIds/<uid>   {courses:[{className, classGrade, coursID}], siteClasses:{classGrade: ourClassId}}
2. The school's student ids, imported by the OWNER from his own Nigri export: b3Private/nigriStudentIds/main   {ids:{ourStudentId: childID}}
   Only the childID is stored for a student (no names, grades, addresses, phones or emails). Names are used in the owner's browser
   to match and are never sent here.
Only whitelisted fields are ever kept (anything else in a request is dropped before saving).
"""
import re
import time

from nigri_login_store import LoginStoreError

IDS_PATH = 'b3Private/nigriIds'
MAX_COURSES, MAX_STUDENTS = 200, 3000
_ID = re.compile(r'\d{1,12}')
_SAFE = re.compile(r'[A-Za-z0-9_-]{1,100}')


def _text(value, limit):
    return re.sub(r'\s+', ' ', str(value or '')).strip()[:limit]


def clean_payload(body):
    """Whitelist and validate a teacher's PUT body. Raises ValueError with a plain sentence when it is not usable."""
    if not isinstance(body, dict):
        raise ValueError('Send the classes to save.')
    courses = body.get('courses')
    if not isinstance(courses, list):
        raise ValueError('Send the classes to save.')
    if len(courses) > MAX_COURSES:
        raise ValueError('That is more classes than expected.')
    out_courses = []
    for c in courses:
        if not isinstance(c, dict) or not _ID.fullmatch(str(c.get('coursID') or '')):
            raise ValueError('A class had no valid Nigri class id.')
        out_courses.append({'className': _text(c.get('className'), 120), 'classGrade': _text(c.get('classGrade'), 60), 'coursID': str(c['coursID'])})
    site_classes = {}
    raw = body.get('siteClasses')
    if raw is not None:
        if not isinstance(raw, dict) or len(raw) > MAX_COURSES:
            raise ValueError('The matched classes were not valid.')
        for grade, cid in raw.items():
            if not _SAFE.fullmatch(str(cid or '')):
                raise ValueError('A matched class id was not valid.')
            site_classes[_text(grade, 60)] = str(cid)
    return {'courses': out_courses, 'siteClasses': site_classes}


def clean_student_ids(body):
    """The owner's import: {ids:{ourStudentId: childID}} -> the same, validated. Nothing but ids is kept."""
    ids = body.get('ids') if isinstance(body, dict) else None
    if not isinstance(ids, dict):
        raise ValueError('Send the student ids to save.')
    if len(ids) > MAX_STUDENTS:
        raise ValueError('That is more students than expected.')
    out = {}
    for sid, child in ids.items():
        if not _SAFE.fullmatch(str(sid or '')) or not _ID.fullmatch(str(child or '')):
            raise ValueError('A student id or Nigri id was not valid.')
        out[str(sid)] = str(child)
    if len(set(out.values())) != len(out):
        raise ValueError('Two students had the same Nigri id.')
    return {'ids': out}


class IdsStore:
    def __init__(self, backend):
        self.backend = backend

    @staticmethod
    def _path(uid):
        if not _SAFE.fullmatch(str(uid or '')):
            raise LoginStoreError('Invalid user')
        return '%s/%s' % (IDS_PATH, uid)

    def save(self, uid, payload, now=None):
        record = dict(payload, savedAt=int((now if now is not None else time.time()) * 1000))
        self.backend.write_path(self._path(uid), record)
        return self.summary(record)

    @staticmethod
    def summary(record):
        if not record:
            return {'saved': False}
        courses = record.get('courses') or []
        return {'saved': True, 'savedAt': record.get('savedAt'), 'classCount': len({c.get('classGrade') for c in courses}),
                'courseCount': len(courses), 'matchedClassCount': len(record.get('siteClasses') or {})}

    def status(self, uid):
        return self.summary(self.backend.read_path(self._path(uid)))

    def get(self, uid):
        return self.backend.read_path(self._path(uid))

    def remove(self, uid):
        self.backend.delete_path(self._path(uid))


STUDENT_IDS_PATH = 'b3Private/nigriStudentIds/main'


class StudentIdsStore:
    """The one school-wide record of ourStudentId -> Nigri childID. Written only by the owner's route."""

    def __init__(self, backend):
        self.backend = backend

    def save(self, payload, now=None):
        record = dict(payload, savedAt=int((now if now is not None else time.time()) * 1000))
        self.backend.write_path(STUDENT_IDS_PATH, record)
        return {'saved': True, 'savedAt': record['savedAt'], 'count': len(record['ids'])}

    def read(self):
        record = self.backend.read_path(STUDENT_IDS_PATH)
        if not record:
            return {'saved': False, 'ids': {}}
        return {'saved': True, 'savedAt': record.get('savedAt'), 'ids': record.get('ids') or {}, 'count': len(record.get('ids') or {})}
