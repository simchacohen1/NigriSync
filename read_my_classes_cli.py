"""Try the first sign-in class reader yourself, safely (read only).

    python read_my_classes_cli.py

Asks for your own Nigri username and password (typed here, hidden, never saved, logged or sent anywhere), signs in once, reads
your classes and course ids, and prints only counts, class names and ids. It does not read any students. Nothing is saved or
changed on Nigri, and no file is written.
"""
import getpass
import sys

import nigri_course_reader as R
import nigri_directory as D


def main(argv):
    if '--help' in argv or '-h' in argv:
        print('Read-only check of your own Nigri classes. Nothing is saved or changed on Nigri.')
        print('Run: python read_my_classes_cli.py')
        return 0
    print('Read-only check of your own Nigri classes. Nothing is saved or changed on Nigri.')
    username = input('Nigri username: ').strip()
    password = getpass.getpass('Nigri password (hidden): ')
    try:
        out = D.read_directory(username, password, R.playwright_launcher('chrome'))
    except D.DirectoryError as exc:
        print('')
        print('Stopped: %s' % exc)
        return 1
    except Exception as exc:
        print('')
        print('Stopped: could not complete the check (%s).' % type(exc).__name__)
        return 1
    finally:
        password = None
    print('')
    print('Found %d classes, %d courses.' % (out['classCount'], len(out['courses'])))
    for g in out['grades']:
        cs = [c for c in out['courses'] if c['classGrade'] == g['classGrade']]
        print('  %s: course ids %s' % (g['classGrade'], ', '.join(c['coursID'] for c in cs)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
