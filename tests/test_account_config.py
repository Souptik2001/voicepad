import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from app import create_app


class AccountConfigTests(unittest.TestCase):
    def test_unfilled_resend_template_does_not_break_private_mode(self):
        template = Path(__file__).resolve().parents[1] / '.env.resend.example'
        values = dict(line.split('=', 1) for line in template.read_text().splitlines()
                      if line.strip() and not line.lstrip().startswith('#'))
        with tempfile.TemporaryDirectory() as state, patch.dict('os.environ', values, clear=True):
            self.assertIsNone(create_app(state_dir=state).state.account_config.mailer)

    def test_unconfigured_server_keeps_mail_disabled(self):
        with tempfile.TemporaryDirectory() as state, patch.dict('os.environ', {}, clear=True):
            settings = create_app(state_dir=state).state.account_config
        self.assertIsNone(settings.admin_email)
        self.assertIsNone(settings.mailer)

    def test_configured_admin_without_resend_is_valid(self):
        with tempfile.TemporaryDirectory() as state, patch.dict('os.environ', {
            'VOICEPAD_ADMIN_EMAIL': 'owner@example.com',
        }, clear=True):
            settings = create_app(state_dir=state).state.account_config
        self.assertEqual(settings.admin_email, 'owner@example.com')
        self.assertIsNone(settings.mailer)

    def test_partial_mail_config_fails_without_echoing_values(self):
        for values in [{'RESEND_API_KEY': 're_secret_fixture'}, {'RESEND_FROM': 'login@example.com'}]:
            with self.subTest(keys=list(values)), tempfile.TemporaryDirectory() as state, patch.dict('os.environ', values, clear=True):
                with self.assertRaisesRegex(ValueError, 'must both be set') as error:
                    create_app(state_dir=state)
                self.assertNotIn('re_secret_fixture', str(error.exception))

    def test_rejects_malformed_admin(self):
        with tempfile.TemporaryDirectory() as state, patch.dict('os.environ', {
            'VOICEPAD_ADMIN_EMAIL': 'owner@example.com, someone@example.com',
        }, clear=True):
            with self.assertRaisesRegex(ValueError, 'VOICEPAD_ADMIN_EMAIL'):
                create_app(state_dir=state)


class ResendTests(unittest.IsolatedAsyncioTestCase):
    def mailer(self, handler):
        with tempfile.TemporaryDirectory() as state, patch.dict('os.environ', {
            'VOICEPAD_ADMIN_EMAIL': 'owner@example.com', 'RESEND_API_KEY': 're_secret_fixture',
            'RESEND_FROM': 'Voicepad <login@example.com>',
        }, clear=True):
            return create_app(state_dir=state, mail_transport=httpx.MockTransport(handler)).state.account_config.mailer

    async def test_send_otp_preserves_leading_zeroes_and_uses_only_resend(self):
        def handler(request):
            self.assertEqual(str(request.url), 'https://api.resend.com/emails')
            self.assertEqual(request.method, 'POST')
            self.assertEqual(request.headers['Authorization'], 'Bearer re_secret_fixture')
            body = json.loads(request.content)
            self.assertEqual(body['from'], 'Voicepad <login@example.com>')
            self.assertEqual(body['to'], ['tester@example.com'])
            self.assertIn('041793', body['text'])
            self.assertNotIn('041793', body['subject'])
            return httpx.Response(200, json={'id': 'test-email'})

        mailer = self.mailer(handler)
        self.assertNotIn('re_secret_fixture', repr(mailer))
        self.assertEqual(await mailer.send_code('tester@example.com', '041793'), 'test-email')

    async def test_rejection_is_redacted_and_redirect_is_not_followed(self):
        from account_config import MailDeliveryError

        for status in (307, 422, 429, 500):
            with self.subTest(status=status):
                calls = []

                def handler(request):
                    calls.append(str(request.url))
                    return httpx.Response(status, headers={'Location': 'https://elsewhere.example/'}, text='sensitive response')

                with self.assertRaises(MailDeliveryError) as error:
                    await self.mailer(handler).send_code('tester@example.com', '041793')
                self.assertEqual(calls, ['https://api.resend.com/emails'])
                self.assertNotIn('sensitive response', str(error.exception))

    async def test_rejects_invalid_recipient_before_send(self):
        def handler(request):
            self.fail('Malformed recipient must not be sent')

        with self.assertRaises(ValueError):
            await self.mailer(handler).send_code('tester@example.com, other@example.com', '041793')
