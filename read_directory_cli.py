"""Run this yourself to see HOW Nigri's class and student pages are built. Read only.

    python read_directory_cli.py

It asks for your Nigri username and password (typed here, hidden, never saved or printed) and signs in once. It then:
  1. reads the class/course picker (class names such as "B3 ET - Morning Class 1" and their numbers),
  2. opens ONE course per class and looks at the SHAPE of the student rows (tag names, CSS class names, how many words a
     cell holds, whether it holds an input) - never a student's name, attendance or any text from a row,
  3. looks at the School Marks page for the "Create New Mark" control and the grade dropdown (class names only).
It cannot save, submit or change anything on Nigri: every request except the one sign-in is a plain read, and anything
else is stopped and listed. A copy of what it printed is written to nigri-directory-structure.json next to this file.
You can paste what it printed to Claude: it holds no student names and no password.
"""
import getpass
import json
import sys
from pathlib import Path

import nigri_course_reader as R
import nigri_directory_inspect as D


def show_rows(frames):
    for f in frames:
        if f.get('note'):
            print('    frame: %s -> %s' % (f.get('frame'), f['note']))
            continue
        rows = f['rows']
        print('    frame %s (%s): %d rows have an attend_<number> box' % (f.get('frameName') or '-', f.get('frame'), rows['idInputCount']))
        print('      field-name families seen (name prefix: how many): %s' % json.dumps(rows['namePrefixes']))
        for i, row in enumerate(rows['sample']):
            print('      sample row %d: <%s class=%s id=%s> attributes=%s' % (i + 1, row['tag'], row['cls'], row['id'], row['attributeNames']))
            print('        inputs in row: %s' % row['inputNamesInRow'])
            for j, c in enumerate(row['cells']):
                print('        cell %d: <%s class=%s> %d chars, %d words, input=%s, link=%s' % (j, c['tag'], c['cls'], c['chars'], c['words'], c['hasInput'], c['hasLink']))


def show(result):
    print('\n==== SIGN-IN: %s ====\n%s' % (result['signIn'], result['signInDetail']))
    for step in result.get('steps', []):
        print('STEP: ' + step)
    if result.get('courses') is not None:
        print('\nCourses in the picker (%d):' % len(result['courses']))
        for c in result['courses']:
            print('  value %-8s %s' % (c['value'], c['name']))
    for cls in result.get('classes', []):
        print('\nClass "%s" - opened course "%s"' % (cls['class'], cls['openedCourse']))
        if cls.get('note'):
            print('    ' + cls['note'])
        show_rows(cls.get('frames', []))
    mp = result.get('marksPage')
    if mp:
        print('\nSchool Marks page:')
        if mp.get('note'):
            print('  ' + mp['note'])
        else:
            for c in mp.get('createNewMark', []):
                print('  "Create New Mark" control: <%s> address=%s blocked-by-safety-guard=%s onclick=%s' % (c['tag'], c['address'], c['blockedByGuard'], c['hasOnclick']))
            if not mp.get('createNewMark'):
                print('  no "Create New Mark" control found')
            print('  grade dropdown (select#testGradeID) on the page without clicking: %s' % mp['gradePickerOnPage'])
            for g in mp.get('grades') or []:
                print('    value %-8s %s' % (g['value'], g['name']))
    if result.get('blockedWrites'):
        print('\nSTOPPED REQUESTS (nothing was changed on Nigri):')
        for w in result['blockedWrites']:
            print('  ' + w)
    elif result.get('blockedRequests'):
        print('\nPlain reads that were skipped by the safety guard: %d' % len(result['blockedRequests']))
        for w in result['blockedRequests'][:20]:
            print('  ' + w)


def main():
    print('Read-only look at the layout of your Nigri class and student pages. Nothing will be saved or changed on Nigri.')
    username = input('Nigri username: ').strip()
    password = getpass.getpass('Nigri password (hidden): ')
    try:
        result = D.login_and_inspect_directory(username, password, R.playwright_launcher('chrome'))
    except Exception as exc:
        print('\nStopped: could not complete the check (%s).' % type(exc).__name__)
        return 1
    finally:
        password = None
    show(result)
    Path(__file__).with_name('nigri-directory-structure.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print('\nSaved a copy (no student names) to nigri-directory-structure.json')
    return 0


if __name__ == '__main__':
    sys.exit(main())
