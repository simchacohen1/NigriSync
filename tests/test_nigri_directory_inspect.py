import json
import re
import unittest

import nigri_directory_inspect as D


class GroupingTests(unittest.TestCase):
    def test_group_name(self):
        self.assertEqual(D.group_name('B3 ET - Morning Class 1'), 'B3 ET')
        self.assertEqual(D.group_name('Alef Boys'), 'Alef Boys')

    def test_one_course_per_class_skips_shared_rooms_and_bad_values(self):
        opts = [
            {'value': '1', 'name': 'B3 ET - Davening'}, {'value': '2', 'name': 'B3 ET - Morning Class 1'},
            {'value': '3', 'name': 'Conference Room'}, {'value': '', 'name': 'B3 WT - Davening'},
            {'value': 'x', 'name': 'B3 WT - Morning Class 1'}, {'value': '5', 'name': 'B3 WT - Morning Class 2'},
            {'value': '6', 'name': 'Alef - Davening'}, {'value': '7', 'name': 'Beis - Davening'},
        ]
        got = [(g, o['value']) for g, o in D.pick_one_course_per_group(opts)]
        self.assertEqual(got, [('B3 ET', '1'), ('B3 WT', '5'), ('Alef', '6')])   # capped at 3 classes

    def test_empty(self):
        self.assertEqual(D.pick_one_course_per_group(None), [])


class ShapeOnlyTests(unittest.TestCase):
    def test_unexpected_text_is_dropped(self):
        # A page script that (wrongly) returned names must not get them through.
        info = {'idInputCount': 11, 'namePrefixes': {'attend': 11, 'bad': 'Cohen Moshe'},
                'sample': [{'tag': 'tr', 'cls': 'row', 'id': 'r#', 'attributeNames': ['class'], 'inputNamesInRow': ['attend_#'],
                            'studentName': 'Cohen Moshe', 'text': 'Cohen Moshe',
                            'cells': [{'tag': 'td', 'cls': 'name', 'id': None, 'chars': 11, 'words': 2, 'hasInput': False,
                                       'hasLink': False, 'text': 'Cohen Moshe'}]}] * 5}
        out = D.summarize_rows(info)
        self.assertEqual(len(out['sample']), D.MAX_SAMPLE_ROWS)
        self.assertNotIn('Cohen', json.dumps(out))
        self.assertEqual(out['namePrefixes'], {'attend': 11})
        self.assertEqual(set(out['sample'][0]['cells'][0]), {'tag', 'cls', 'id', 'chars', 'words', 'hasInput', 'hasLink'})

    def test_not_a_dict(self):
        self.assertEqual(D.summarize_rows(None)['idInputCount'], 0)


class FakeFrame:
    name = 'attend'
    url = 'https://www.nigrijewishonlineschool.com/main/default_os_prog.asp?section=teachers&subSection=attendance&x=1'

    def evaluate(self, js, *a):
        raise RuntimeError('boom')


class FakePage:
    frames = [FakeFrame()]


class FrameErrorTests(unittest.TestCase):
    def test_script_error_becomes_a_note(self):
        found = D.inspect_rows_in_frames(FakePage())
        self.assertEqual(len(found), 1)
        self.assertIn('could not inspect (RuntimeError)', found[0]['note'])
        self.assertNotIn('x=1', found[0]['frame'])      # query values are hidden


class SourceSafetyTests(unittest.TestCase):
    def test_scripts_never_read_row_text(self):
        # ROWS_JS may count characters and words but must not return textContent itself.
        body = D.ROWS_JS
        self.assertNotRegex(body, r'text:\s*text')
        self.assertNotRegex(body, r'(?<!const )text\s*,\s*\n')
        self.assertEqual(len(re.findall(r'textContent', body)), 1)   # read once, only to measure length and words

    def test_no_write_requests_in_module(self):
        with open(D.__file__, encoding='utf-8') as fh:
            src = fh.read()
        for bad in ('.click(', 'set_checked', '.check(', 'page.fill(', 'press('):
            if bad == 'page.fill(':
                self.assertEqual(src.count(bad), 2)        # only the sign-in username and password
            elif bad == '.click(':
                self.assertEqual(src.count(bad), 1)        # only the sign-in button
            else:
                self.assertNotIn(bad, src)


if __name__ == '__main__':
    unittest.main()
