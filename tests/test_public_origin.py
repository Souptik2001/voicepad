import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from app import create_app


class PublicOriginTests(unittest.TestCase):
    def test_public_root_and_private_subpath_keep_independent_hosts_and_origins(self):
        with tempfile.TemporaryDirectory() as state, patch.dict(os.environ, {
            'VOICEPAD_ACCOUNTS': '1', 'VOICEPAD_BASE_PATH': '/voicepad',
            'VOICEPAD_ADMIN_EMAIL': 'owner@example.com', 'RESEND_API_KEY': 're_fixture',
            'RESEND_FROM': 'login@example.com', 'VOICEPAD_SECONDARY_ORIGIN': 'https://pilot.example.com',
            'VOICEPAD_LEGACY_REDIRECT_HOST': 'pad.example.com',
        }, clear=True):
            app = create_app(state_dir=state, public_origin='https://pad.example.com:10443')
            with TestClient(app, base_url='https://pilot.example.com') as public:
                self.assertEqual(public.get('/', follow_redirects=False).headers.get('Location'), '/login')
                self.assertEqual(public.get('/api/profiles').status_code, 401)
                self.assertEqual(public.get('/api/admin/status').status_code, 403)
                self.assertEqual(public.get('/admin', follow_redirects=False).status_code, 403)
                self.assertEqual(public.get('/', headers={'Sec-Fetch-Site':'cross-site','Sec-Fetch-Mode':'navigate'}, follow_redirects=False).headers.get('Location'), '/login')
                action = '/api/account/verify'
                headers = {'X-Requested-With': 'voicepad'}
                self.assertEqual(public.post(action, headers={**headers, 'Origin': 'https://pad.example.com:10443'}, json={}).status_code, 403)
                self.assertEqual(public.post(action, headers={**headers, 'Origin': 'https://pilot.example.com'}, json={}).status_code, 422)
                self.assertEqual(public.get('/api/account/config', headers={'Host':'pilot.example.com:10443'}).status_code, 400)
            with TestClient(app, base_url='https://pad.example.com:10443') as private:
                self.assertEqual(private.get('/', follow_redirects=False).headers.get('Location'), '/voicepad/login')
            with TestClient(app, base_url='https://pad.example.com') as legacy:
                self.assertEqual(legacy.get('/', follow_redirects=False).headers.get('Location'), 'https://pad.example.com:10443/voicepad/')

    def test_secondary_origin_requires_accounts(self):
        with tempfile.TemporaryDirectory() as state, patch.dict(os.environ, {
            'VOICEPAD_ACCOUNTS': '0', 'VOICEPAD_SECONDARY_ORIGIN': 'https://pilot.example.com',
        }, clear=True):
            with self.assertRaises(ValueError):
                create_app(state_dir=state)
