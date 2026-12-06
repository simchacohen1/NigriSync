"""Where a teacher's confirmed Nigri class IDs are kept: b3Private/nigriIds/<uid> (server only, like nigriLogins).

Only these fields are ever kept (anything else in a request is dropped before saving):
    courses: Class_Name, Class_Grade, coursID
    boys:    childID, student name, Class_Grade, and our own match (site class + student id) when he confirmed one
No passwords, addresses, phones or emails ever reach this file: the reader never returns them, and this module rejects any
other field. The database rules are untouched: the server writes with its own service account, browsers cannot read the path.
"""
import re
import time

from nigri_login_store import LoginStoreError

IDS_PATH = 'b3Private/nigriIds'
MAX_COURSES, MAX_BOYS = 200, 1500
_ID = re.compile(r'\d{1,12}')
_SAFE = re.compile(r'[A-Za-z0-9_-]{1,100}')


def _text(value, limit):
    return re.sub(r'\s+', ' ', str(value or '')).strip()[:limit]


def clean_payload(body):
    """Whitelist and validate a PUT body. Raises ValueError with a plain sentence when it is not usable."""
    if not isinstance(body, dict):
        raise ValueError('Send the classes and boys to save.')
    courses, boys = body.get('courses'), body.get('boys')
    if not isinstance(courses, list) or not isinstance(boys, list):
        raise ValueError('Send the classes and boys to save.')
    if len(courses) > MAX_COURSES or len(boys) > MAX_BOYS:
        raise ValueError('That is more classes or boys than expected.')
    out_courses, out_boys, seen = [], [], set()
    for c in courses:
        if not isinstance(c, dict) or not _ID.fullmatch(str(c.get('coursID') or '')):
            raise ValueError('A class had no valid Nigri class id.')
        out_courses.append({'className': _text(c.get('className'), 120), 'classGrade': _text(c.get('classGrade'), 60), 'coursID': str(c['coursID'])})
    for b in boys:
        if not isinstance(b, dict) or not _ID.fullmatch(str(b.get('childID') or '')):
            raise ValueError('A boy had no valid Nigri id.')
        if str(b['childID']) in seen:
            continue
        seen.add(str(b['childID']))
        row = {'childID': str(b['childID']), 'name': _text(b.get('name'), 80), 'classGrade': _text(b.get('classGrade'), 60)}
        for key in ('siteClass', 'siteStudentId'):
            if b.get(key):
                if not _SAFE.fullmatch(str(b[key])):
                    raise ValueError('A matched class or student id was not valid.')
                row[key] = str(b[key])
        out_boys.append(row)
    return {'courses': out_courses, 'boys': out_boys}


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
        boys = record.get('boys') or []
        return {'saved': True, 'savedAt': record.get('savedAt'), 'classCount': len({c.get('classGrade') for c in record.get('courses') or []}),
                'courseCount': len(record.get('courses') or []), 'boyCount': len(boys),
                'matchedCount': len([b for b in boys if b.get('siteStudentId')])}

    def status(self, uid):
        return self.summary(self.backend.read_path(self._path(uid)))

    def get(self, uid):
        return self.backend.read_path(self._path(uid))

    def remove(self, uid):
        self.backend.delete_path(self._path(uid))
