"""Try the first sign-in class reader yourself, safely (read only).

    python read_my_classes_cli.py

Asks for your own Nigri username and password (typed here, hidden, never saved, logged or sent anywhere), signs in once, reads
your classes and boys, and prints only counts, class names and ids, and boys as initials + id. Nothing is saved or changed on
Nigri, and no file is written. Add --full to print the boys' names too (on your own screen only).
"""
import getpass
import sys

import nigri_course_reader as R
import nigri_directory as D


def initials(name):
    return ' '.join(w[0] + '.' for w in str(name or '').split()) or '(no name found)'


def main(argv):
    if '--help' in argv or '-h' in argv:
        print('Read-only check of your own Nigri classes. Nothing is saved or changed on Nigri.')
        print('Run: python read_my_classes_cli.py   (add --full to print the boys names on your own screen)')
        return 0
    full = '--full' in argv
    print('Read-only check of your own Nigri classes. Nothing is saved or changed on Nigri.')
    username = input('Nigri username: ').strip()
    password = getpass.getpass('Nigri password (hidden): ')
    try:
        diagnostics = []
        out = D.read_directory(username, password, R.playwright_launcher('chrome'), diagnostics)
    except D.DirectoryError as exc:
        print('\nStopped: %s' % exc)
        return 1
    except Exception as exc:
        print('\nStopped: could not complete the check (%s).' % type(exc).__name__)
        return 1
    finally:
        password = None
    print('\nFound %d classes, %d boys.' % (out['classCount'], out['boyCount']))
    for g in out['grades']:
        cs = [c for c in out['courses'] if c['classGrade'] == g['classGrade']]
        print('\n%s: %d courses (ids %s), %d boys' % (g['classGrade'], len(cs), ', '.join(c['coursID'] for c in cs), len(g['boys'])))
        for b in g['boys']:
            print('   %s  %s' % (b['childID'], b['name'] if full else initials(b['name'])))
    if diagnostics:
        print()
        print('No boys were found for %d class(es). Where the page keeps things (counts and names only, no student text):' % len(diagnostics))
        for d in diagnostics:
            print()
            print('  %s (opened: %s)' % (d['class'], d['openedCourse']))
            for f in d['frames']:
                print('    frame name=%r %s' % (f.get('name'), f.get('frame')))
                print('      rows=%s inputs=%s attend_ inputs=%s iframes=%s' % (f.get('rows'), f.get('inputs'), f.get('attendInputs'), f.get('iframes')))
                print('      text length=%s jquery loaded=%s date controls=%s script hosts=%s' % (f.get('textLength'), f.get('jquery'), f.get('dateControls'), f.get('scriptHosts')))
                if f.get('prefixes'): print('      input names: %s' % ', '.join('%s x%d' % kv for kv in f['prefixes'].items()))
                if f.get('note'): print('      %s' % f['note'])
            if d['blocked']: print('    blocked requests: %s' % '; '.join(d['blocked']))
        print()
        print('Paste this part back to Claude.')
    nameless = sum(1 for g in out['grades'] for b in g['boys'] if not b['name'])
    if nameless:
        print('\n%d boys had no readable name. Tell Claude so the name reading can be fixed.' % nameless)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
