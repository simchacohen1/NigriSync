"""Check on real Nigri which subjects a class has, safely (read only).

    python read_mark_subjects_cli.py "B7 ET 1"

Asks for your own Nigri login (typed here, hidden, never saved), opens the BLANK mark page, chooses the class, and prints the
subject names and numbers. It makes no mark, reads no students and writes no file. If Nigri would have to be sent anything other
than a plain page read, it stops and prints that address with its values hidden.
"""
import getpass
import sys

import nigri_course_reader as R
import nigri_mark_subjects as M
from nigri_marks_sections import is_known_section


def main(argv):
    if len(argv) != 1 or not is_known_section(argv[0]):
        print('Run it with one Nigri class, for example: python read_mark_subjects_cli.py "B7 ET 1"')
        return 2
    print('Read-only check of the subjects of %s. No mark is made.' % argv[0])
    username = input('Nigri username: ').strip()
    password = getpass.getpass('Nigri password (hidden): ')
    try:
        subjects = M.read_subjects(username, password, argv[0], R.playwright_launcher('chrome'))
    except M.SubjectsError as exc:
        print('\nStopped: %s' % exc)
        return 1
    except Exception as exc:
        print('\nStopped: could not complete the check (%s).' % type(exc).__name__)
        return 1
    finally:
        password = None
    print('\n%s has %d subjects:' % (argv[0], len(subjects)))
    for s in subjects:
        print('  %s  %s' % (s['id'].rjust(6), s['label']))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
