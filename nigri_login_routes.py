"""Teacher screen routes for his own Nigri login: status, save/replace, remove (issue 550, step 2).

Off unless NIGRI_LOGIN_ENABLED=1, so deploying this code changes nothing by itself. Never contacts Nigri: it only
stores the encrypted login (nigri_login_store). Responses carry only {saved, hint, updatedAt}, never a password.
Settings (Render): NIGRI_LOGIN_ENABLED, FIREBASE_PROJECT_ID (default b3-games; staging uses its own project),
NIGRI_LOGIN_WORKSPACE (default b3-2026), plus the store settings (NIGRI_LOGIN_KEYS, FIREBASE_*).
Schools (B3-games#631): every request also needs the caller's school to have "Syncs to Nigri" on, or the caller to be
the owner (NIGRI_OWNER_EMAIL, default the production owner; staging sets its own). See nigri_school_access.py.
"""
import hmac
import logging
import os
import sys
import threading
import time

from flask import Blueprint, jsonify, request

from nigri_login_store import LoginStoreError, store_from_environment
import nigri_school_access as A

bp = Blueprint('nigri_login', __name__)
log = logging.getLogger('nigri.auth')
# Under gunicorn the app's own loggers can end up with no handler, so the reason lines never reach Render's Logs.
# Give this logger its own stderr handler (flushes every line) and stop it from printing twice.
if not any(getattr(h, '_nigri', False) for h in log.handlers):
    _handler = logging.StreamHandler(sys.stderr)
    _handler._nigri = True
    _handler.setFormatter(logging.Formatter('%(levelname)s %(name)s: %(message)s'))
    log.addHandler(_handler)
    log.setLevel(logging.INFO)
    log.propagate = False
_lock = threading.Lock()
_hits = {}
LIMIT, WINDOW = 12, 60   # at most 12 requests per teacher per minute
MAX_BODY = 2048
_store = None
_teacher_check = None   # tests replace these three; production builds them from the environment
_school_check = None


def enabled():
    return os.environ.get('NIGRI_LOGIN_ENABLED') == '1'


def project_id():
    return os.environ.get('FIREBASE_PROJECT_ID', 'b3-games')


def _verify_token(token):
    import firebase_token
    claims, reason = firebase_token.verify(token, project_id())
    if reason:
        request.environ['nigri_refusal'] = 'sign-in token refused: ' + reason
    return claims


def _is_teacher(uid):
    """True only for an active teacher of the workspace (checked server-side in Firebase)."""
    if _teacher_check is not None:
        return _teacher_check(uid)
    from nigri_login_store import FirebaseRestBackend
    ws = os.environ.get('NIGRI_LOGIN_WORKSPACE', 'b3-2026')
    return FirebaseRestBackend().read_path('b3Games/workspaces/%s/teachers/%s/active' % (ws, uid)) is True


def _refused(reason):
    """Log WHY a request was refused. Reason text only: never the token, the email, the uid or any password."""
    request.environ['nigri_refusal'] = reason
    log.warning('Nigri request refused (%s %s): %s', request.method, request.path, reason)


def _unauthorized():
    """The 401 answer. 'reason' is a plain label (never a token, email, id or password) so the page can show it."""
    return _reply({'error': 'unauthorized', 'reason': request.environ.get('nigri_refusal', '')}, 401)


def _who_allowed(uid, claims):
    """True if the verified person is the owner or an active teacher; logs the reason when not."""
    try:
        if A.is_owner(claims, owner_email()):
            return True
    except Exception as exc:
        _refused('owner check failed (%s)' % type(exc).__name__)
        return False
    try:
        if _is_teacher(uid):
            return True
    except Exception as exc:
        # LoginStoreError messages are fixed phrases (e.g. 'FIREBASE_DATABASE_URL is not set up correctly',
        # 'Could not reach the login storage (status 401)'): safe to show. Any other error: its type only.
        detail = ': %s' % exc if type(exc).__name__ == 'LoginStoreError' else ''
        _refused('could not read the teacher list (%s%s)' % (type(exc).__name__, detail))
        return False
    _refused('signed in, but not the owner and not an active teacher in the teacher list')
    return False


def _get_store():
    global _store
    if _store is None:
        _store = store_from_environment()
    return _store


def owner_email():
    return A.owner_email()


def _caller():
    """(uid, claims) of a verified Google sign-in, else (None, None). The old shared key never counts here."""
    header = request.headers.get('Authorization', '')
    if not header.startswith('Bearer '):
        _refused('no sign-in token was sent')
        return None, None
    try:
        claims = _verify_token(header[7:])
        uid = claims and claims.get('sub')
        return (uid, claims) if uid else (None, None)
    except Exception as exc:
        _refused('sign-in check crashed (%s)' % type(exc).__name__)
        return None, None


def teacher_uid():
    """Verified Google sign-in of the owner or an active teacher, else None."""
    uid, claims = _caller()
    if not uid:
        return None
    try:
        return uid if A.is_owner(claims, owner_email()) or _is_teacher(uid) else None
    except Exception:
        return None


def _school_access(uid, claims):
    """May he use Nigri? His school must have "Syncs to Nigri" on (nigri_school_access). Checked on every request."""
    if _school_check is not None:
        return _school_check(uid, claims)
    workspace = os.environ.get('NIGRI_LOGIN_WORKSPACE', 'b3-2026')
    return A.nigri_access(_read_path, workspace, uid, claims, owner_email())


def _limited(uid):
    now = time.time()
    with _lock:
        recent = [t for t in _hits.get(uid, []) if now - t < WINDOW]
        if len(recent) >= LIMIT:
            _hits[uid] = recent
            return True
        recent.append(now)
        _hits[uid] = recent
    return False


def _reply(body, status=200):
    response = jsonify(body)
    response.headers['Cache-Control'] = 'no-store'
    return response, status


def teacher_sync_credentials():
    """For the real sync routes (e.g. /sync-marks) when the caller is a TEACHER, not the owner or the old key.
    Returns (credentials, None) to log in to Nigri as him, or (None, (response, status)) to refuse.
    Same rules as the login screen: active teacher, his school syncs to Nigri, his own saved login, checked every time.
    Credentials never leave the server."""
    if not enabled():
        return None, _reply({'error': 'unauthorized'}, 401)
    uid, claims = _caller()
    try:
        if not uid or not _is_teacher(uid):
            return None, _reply({'error': 'unauthorized'}, 401)
    except Exception:
        return None, _reply({'error': 'unauthorized'}, 401)
    if _limited(uid):
        return None, _reply({'error': 'Too many tries. Wait a minute.'}, 429)
    try:
        access = _school_access(uid, claims)
    except Exception:
        return None, _reply({'error': 'Could not check right now.'}, 500)
    if not access.get('allowed'):
        if access.get('reason') == 'not_teacher':
            return None, _reply({'error': 'unauthorized'}, 401)
        reason = access.get('reason', 'school_off')
        return None, _reply({'error': A.MESSAGES.get(reason, A.MESSAGES['school_off']), 'code': reason}, 403)
    try:
        store = _get_store()
        if access.get('reset_at'):
            store.drop_if_saved_before(uid, access['reset_at'])
        credentials = store.get_credentials(uid)
    except LoginStoreError as exc:
        return None, _reply({'error': str(exc)}, 500)
    if credentials is None:
        return None, _reply({'error': 'Connect your Nigri account first.', 'code': 'no_login'}, 409)
    return credentials, None


@bp.before_request
def _gate():
    if request.method == 'OPTIONS':
        return None
    if not enabled():
        return _reply({'error': 'not found'}, 404)
    uid, claims = _caller()
    allowed_person = bool(uid) and _who_allowed(uid, claims)
    if not allowed_person:
        return _unauthorized()
    if _limited(uid):
        return _reply({'error': 'Too many tries. Wait a minute.'}, 429)
    try:
        access = _school_access(uid, claims)
    except Exception as exc:
        _refused('school check failed (%s)' % type(exc).__name__)
        return _reply({'error': 'Could not check right now.'}, 500)
    # Removing his own saved login is always allowed; everything else needs a school that syncs to Nigri.
    removing = request.method == 'DELETE' and request.path == '/nigri-login'
    if not access.get('allowed') and not removing:
        _refused('school rule: %s' % access.get('reason', 'school_off'))
        if access.get('reason') == 'not_teacher':
            return _unauthorized()
        reason = access.get('reason', 'school_off')
        return _reply({'error': A.MESSAGES.get(reason, A.MESSAGES['school_off']), 'code': reason}, 403)
    # Moved to another school by the owner: a login saved before the move is deleted, never used.
    if access.get('reset_at'):
        try:
            _get_store().drop_if_saved_before(uid, access['reset_at'])
        except LoginStoreError as exc:
            return _reply({'error': str(exc)}, 500)
    request.environ['nigri_login_uid'] = uid
    try:
        request.environ['nigri_is_owner'] = bool(A.is_owner(claims, owner_email()))
    except Exception:
        request.environ['nigri_is_owner'] = False
    return None


@bp.route('/nigri-login', methods=['GET'])
def login_status():
    try:
        return _reply(_get_store().status(request.environ['nigri_login_uid']))
    except LoginStoreError as exc:
        return _reply({'error': str(exc)}, 500)


@bp.route('/nigri-login', methods=['PUT'])
def login_save():
    if (request.content_length or 0) > MAX_BODY:
        return _reply({'error': 'Request too large'}, 413)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _reply({'error': 'Invalid request'}, 400)
    try:
        return _reply(_get_store().save(request.environ['nigri_login_uid'], body.get('username'), body.get('password')))
    except LoginStoreError as exc:
        return _reply({'error': str(exc)}, 400)


@bp.route('/nigri-login', methods=['DELETE'])
def login_remove():
    try:
        return _reply(_get_store().remove(request.environ['nigri_login_uid']))
    except LoginStoreError as exc:
        return _reply({'error': str(exc)}, 500)


_reader = None   # tests replace these two; production reads Firebase and has no Nigri course reader yet
_lister = None


def _read_path(path):
    if _reader is not None:
        return _reader(path)
    from nigri_login_store import FirebaseRestBackend
    return FirebaseRestBackend().read_path(path)


@bp.route('/nigri-courses', methods=['GET'])
def course_matches():
    """For one of his classes: its Nigri grade and which course IDs he may sync to (never lists shared rooms)."""
    import nigri_courses as N
    uid = request.environ['nigri_login_uid']
    try:
        try:
            credentials = _get_store().get_credentials(uid)
        except LoginStoreError:
            credentials = None
        workspace = os.environ.get('NIGRI_LOGIN_WORKSPACE', 'b3-2026')
        result = N.course_status(_read_path, workspace, uid, request.args.get('class', ''), credentials,
                                 _lister or N.default_lister())
        return _reply(result)
    except N.MatchError as exc:
        return _reply({'error': exc.message, 'code': exc.code}, 403 if exc.code == 'not_your_class' else 400)
    except Exception:
        return _reply({'error': 'Could not check right now.'}, 500)


# ---------- first sign-in: read his own Nigri class IDs (read only) ----------
# POST /nigri-directory  {username, password}  -> {courses, grades, classCount}: Class_Name, Class_Grade, coursID only (no students).
#   His password is used for this one Nigri sign-in and then dropped: never stored, logged or returned, and every failure is a
#   fixed sentence. The same gate as above applies (signed-in teacher, school syncs to Nigri).
# PUT /nigri-ids  {courses, siteClasses}  -> saves the classes he confirmed (whitelisted fields only) at b3Private/nigriIds/<uid>.
# GET /nigri-ids -> counts only.   DELETE /nigri-ids -> forgets them.
# GET/PUT /nigri-student-ids  -> OWNER ONLY. {ids:{ourStudentId: childID}}: the school's student ids from his own Nigri export,
#   matched in his browser. Only childIDs are stored (b3Private/nigriStudentIds/main).
_directory_reader = None   # tests replace this; production uses nigri_directory.server_reader
_ids_store = None
_dir_hits = {}
DIR_LIMIT, DIR_WINDOW = 3, 600   # at most 3 reads per teacher per 10 minutes (each opens a browser on the service)
MAX_IDS_BODY = 300 * 1024


def _get_ids_store():
    global _ids_store
    if _ids_store is None:
        from nigri_ids_store import IdsStore
        from nigri_login_store import FirebaseRestBackend
        _ids_store = IdsStore(FirebaseRestBackend())
    return _ids_store


def _dir_limited(uid):
    now = time.time()
    with _lock:
        recent = [t for t in _dir_hits.get(uid, []) if now - t < DIR_WINDOW]
        if len(recent) >= DIR_LIMIT:
            _dir_hits[uid] = recent
            return True
        recent.append(now)
        _dir_hits[uid] = recent
    return False


@bp.route('/nigri-directory', methods=['POST'])
def directory_read():
    if (request.content_length or 0) > MAX_BODY:
        return _reply({'error': 'Request too large'}, 413)
    body = request.get_json(silent=True)
    username = body.get('username') if isinstance(body, dict) else None
    password = body.get('password') if isinstance(body, dict) else None
    body = None
    if not isinstance(username, str) or not isinstance(password, str) or not username.strip() or not password or len(username) > 200 or len(password) > 200:
        return _reply({'error': 'Enter your Nigri username and password.'}, 400)
    if _dir_limited(request.environ['nigri_login_uid']):
        return _reply({'error': 'Too many tries. Wait a few minutes.'}, 429)
    import nigri_directory as D
    reader = _directory_reader or D.server_reader
    try:
        directory = reader(username.strip(), password)
    except D.DirectoryError as exc:
        return _reply({'error': str(exc)}, 502)
    except Exception:
        return _reply({'error': 'Could not read your Nigri classes right now'}, 502)
    finally:
        username = password = None
    return _reply(directory)


@bp.route('/nigri-ids', methods=['GET'])
def ids_status():
    try:
        return _reply(_get_ids_store().status(request.environ['nigri_login_uid']))
    except (LoginStoreError, ValueError):
        return _reply({'error': 'Could not use the saved classes right now.'}, 500)


@bp.route('/nigri-ids', methods=['PUT'])
def ids_save():
    if (request.content_length or 0) > MAX_IDS_BODY:
        return _reply({'error': 'Request too large'}, 413)
    from nigri_ids_store import clean_payload
    try:
        payload = clean_payload(request.get_json(silent=True))
    except ValueError as exc:
        return _reply({'error': str(exc)}, 400)
    try:
        return _reply(_get_ids_store().save(request.environ['nigri_login_uid'], payload))
    except (LoginStoreError, ValueError):
        return _reply({'error': 'Could not use the saved classes right now.'}, 500)


# ---------- the subjects a mark can be filed under, for one Nigri class (read only, B3-games #1679) ----------
# GET /nigri-mark-subjects?class_section=B7 ET 1  -> {class_section, subjects:[{id, label}]}
#   Off (404) unless NIGRI_MARK_SUBJECTS=1. The gate above applies. A teacher is read with HIS OWN saved login, so he only gets classes
#   Nigri gives him; the owner with the service's own account, the one his marks are sent with. Kept in memory for 30 minutes.
_subjects_reader = None   # tests replace this; production uses nigri_mark_subjects.server_reader
_subjects_cache = {}
_subjects_hits = {}
SUBJECTS_KEEP, SUBJECTS_LIMIT, SUBJECTS_WINDOW = 1800, 8, 600


def _subjects_limited(uid):
    now = time.time()
    with _lock:
        recent = [t for t in _subjects_hits.get(uid, []) if now - t < SUBJECTS_WINDOW]
        if len(recent) < SUBJECTS_LIMIT:
            recent.append(now)
            _subjects_hits[uid] = recent
            return False
        _subjects_hits[uid] = recent
        return True


@bp.route('/nigri-mark-subjects', methods=['GET'])
def mark_subjects():
    if os.environ.get('NIGRI_MARK_SUBJECTS') != '1':
        return _reply({'error': 'Reading the Nigri subjects is not turned on yet.', 'code': 'subjects_off'}, 404)
    from nigri_marks_sections import is_known_section
    import nigri_mark_subjects as M
    section = request.args.get('class_section', '')
    if not is_known_section(section):
        return _reply({'error': 'That is not a Nigri class.', 'code': 'unknown_class'}, 400)
    uid = request.environ['nigri_login_uid']
    if request.environ.get('nigri_is_owner') is True:
        username, password = os.environ.get('NIGRI_USERNAME'), os.environ.get('NIGRI_PASSWORD')
    else:
        try:
            saved = _get_store().get_credentials(uid)
        except LoginStoreError as exc:
            return _reply({'error': str(exc)}, 500)
        username, password = (saved.username, saved.password) if saved else (None, None)
        saved = None
    if not username or not password:
        return _reply({'error': 'Connect your Nigri account first.', 'code': 'no_login'}, 409)
    key, now = (uid, username, section), time.time()
    with _lock:
        for old in [k for k, v in _subjects_cache.items() if now - v[0] >= SUBJECTS_KEEP]:
            del _subjects_cache[old]
        kept = _subjects_cache.get(key)
    if kept:
        return _reply({'class_section': section, 'subjects': kept[1]})
    if _subjects_limited(uid):
        return _reply({'error': 'Too many tries. Wait a few minutes.', 'code': 'too_many'}, 429)
    try:
        subjects = (_subjects_reader or M.server_reader)(username, password, section)
    except M.SubjectsError as exc:
        return _reply({'error': str(exc), 'code': exc.code}, 403 if exc.code == 'not_your_class' else 502)
    except Exception:
        return _reply({'error': 'Could not read the subjects from Nigri right now.', 'code': 'unreadable'}, 502)
    finally:
        password = None
    with _lock:
        _subjects_cache[key] = (now, subjects)
    return _reply({'class_section': section, 'subjects': subjects})


_student_ids_store = None
MAX_STUDENT_IDS_BODY = 200 * 1024


def _get_student_ids_store():
    global _student_ids_store
    if _student_ids_store is None:
        from nigri_ids_store import StudentIdsStore
        from nigri_login_store import FirebaseRestBackend
        _student_ids_store = StudentIdsStore(FirebaseRestBackend())
    return _student_ids_store


def _owner_only():
    if request.environ.get('nigri_is_owner') is True:
        return None
    return _reply({'error': 'Only the owner can do this.'}, 403)


@bp.route('/nigri-student-ids', methods=['GET'])
def student_ids_read():
    refused = _owner_only()
    if refused:
        return refused
    try:
        return _reply(_get_student_ids_store().read())
    except LoginStoreError as exc:
        return _reply({'error': str(exc)}, 500)


@bp.route('/nigri-student-ids', methods=['PUT'])
def student_ids_save():
    refused = _owner_only()
    if refused:
        return refused
    if (request.content_length or 0) > MAX_STUDENT_IDS_BODY:
        return _reply({'error': 'Request too large'}, 413)
    from nigri_ids_store import clean_student_ids
    try:
        payload = clean_student_ids(request.get_json(silent=True))
    except ValueError as exc:
        return _reply({'error': str(exc)}, 400)
    try:
        return _reply(_get_student_ids_store().save(payload))
    except LoginStoreError as exc:
        return _reply({'error': str(exc)}, 500)


@bp.route('/nigri-ids', methods=['DELETE'])
def ids_remove():
    try:
        _get_ids_store().remove(request.environ['nigri_login_uid'])
        return _reply({'saved': False})
    except LoginStoreError as exc:
        return _reply({'error': str(exc)}, 500)
