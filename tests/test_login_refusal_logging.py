"""Every refusal on the Nigri login routes logs a plain reason, and never a token, email or id."""
import unittest

import app as app_module
import nigri_login_routes as R

UID = 'uidSecret123'
CLAIMS = {'sub': UID, 'email': 'someone@example.com', 'email_verified': True}


class RefusalLogTests(unittest.TestCase):
    def setUp(self):
        self._old = (R._verify_token, R.enabled, R._teacher_check, R._school_check)
        R.enabled = lambda: True
        R._verify_token = lambda token: CLAIMS
        R._school_check = lambda uid, claims: {'allowed': True, 'reason': 'ok'}
        self.client = app_module.app.test_client()

    def tearDown(self):
        R._verify_token, R.enabled, R._teacher_check, R._school_check = self._old

    def _get(self):
        return self.client.get('/nigri-login', headers={'Authorization': 'Bearer tokenSecret999'})

    def test_not_in_teacher_list_is_logged(self):
        R._teacher_check = lambda uid: False
        with self.assertLogs('nigri.auth', level='WARNING') as cm:
            self.assertEqual(self._get().status_code, 401)
        text = '\n'.join(cm.output)
        self.assertIn('not an active teacher', text)
        for secret in (UID, 'someone@example.com', 'tokenSecret999'):
            self.assertNotIn(secret, text)

    def test_teacher_list_unreadable_is_logged_by_type_only(self):
        def boom(uid):
            raise RuntimeError('secret detail ' + uid)
        R._teacher_check = boom
        with self.assertLogs('nigri.auth', level='WARNING') as cm:
            self.assertEqual(self._get().status_code, 401)
        text = '\n'.join(cm.output)
        self.assertIn('could not read the teacher list (RuntimeError)', text)
        self.assertNotIn('secret detail', text)

    def test_missing_token_is_logged(self):
        with self.assertLogs('nigri.auth', level='WARNING') as cm:
            self.assertEqual(self.client.get('/nigri-login').status_code, 401)
        self.assertIn('no sign-in token was sent', '\n'.join(cm.output))

    def test_school_rule_refusal_is_logged(self):
        R._teacher_check = lambda uid: True
        R._school_check = lambda uid, claims: {'allowed': False, 'reason': 'school_off'}
        with self.assertLogs('nigri.auth', level='WARNING') as cm:
            self.assertEqual(self._get().status_code, 403)
        self.assertIn('school rule: school_off', '\n'.join(cm.output))


if __name__ == '__main__':
    unittest.main()


class RefusalReasonInAnswerTests(unittest.TestCase):
    def setUp(self):
        self._old = (R._verify_token, R.enabled, R._teacher_check, R._school_check)
        R.enabled = lambda: True
        R._school_check = lambda uid, claims: {'allowed': True, 'reason': 'ok'}
        self.client = app_module.app.test_client()

    def tearDown(self):
        R._verify_token, R.enabled, R._teacher_check, R._school_check = self._old

    def test_401_carries_a_plain_reason_and_no_secret(self):
        R._verify_token = lambda token: CLAIMS
        R._teacher_check = lambda uid: False
        with self.assertLogs('nigri.auth', level='WARNING'):
            res = self.client.get('/nigri-login', headers={'Authorization': 'Bearer tokenSecret999'})
        body = res.get_json()
        self.assertEqual(res.status_code, 401)
        self.assertEqual(body['error'], 'unauthorized')
        self.assertIn('not an active teacher', body['reason'])
        self.assertNotIn('tokenSecret999', res.get_data(as_text=True))
        self.assertNotIn(UID, res.get_data(as_text=True))

    def test_401_without_token_says_so(self):
        with self.assertLogs('nigri.auth', level='WARNING'):
            body = self.client.get('/nigri-login').get_json()
        self.assertEqual(body['reason'], 'no sign-in token was sent')

    def test_logger_has_its_own_handler(self):
        import logging
        self.assertTrue(any(getattr(h, '_nigri', False) for h in logging.getLogger('nigri.auth').handlers))

