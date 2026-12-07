import json
import os
import re
import tempfile
import unittest
from unittest.mock import patch

import httpx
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
                self.assertEqual(public.get('/api/admin/status').status_code, 401)
                self.assertEqual(public.get('/admin', follow_redirects=False).headers.get('Location'), '/login')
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

    def test_public_provider_controls_require_an_admin_browser_session(self):
        codes = {}
        def mail(request):
            data = json.loads(request.content)
            match = re.search(r'\b[0-9]{6}\b', data['text'])
            assert match
            codes[data['to'][0]] = match.group()
            return httpx.Response(200, json={'id':'fixture'})

        with tempfile.TemporaryDirectory() as state, patch.dict(os.environ, {
            'VOICEPAD_ACCOUNTS': '1', 'VOICEPAD_BASE_PATH': '/voicepad',
            'VOICEPAD_ADMIN_EMAIL': 'owner@example.com', 'RESEND_API_KEY': 're_fixture',
            'RESEND_FROM': 'login@example.com', 'VOICEPAD_SECONDARY_ORIGIN': 'https://pilot.example.com',
        }, clear=True):
            app = create_app(state_dir=state, public_origin='https://pad.example.com:10443', mail_transport=httpx.MockTransport(mail))
            origin = 'https://pilot.example.com'
            headers = {'X-Requested-With': 'voicepad', 'Origin': origin}
            with TestClient(app, base_url=origin, headers=headers) as owner, TestClient(app, base_url=origin, headers=headers) as member:
                for client, email in ((owner, 'owner@example.com'), (member, 'member@example.com')):
                    self.assertEqual(client.post('/api/account/code', json={'email':email}).status_code, 200)
                    self.assertEqual(client.post('/api/account/verify', json={'email':email, 'code':codes[email]}).status_code, 200)
                self.assertEqual(owner.get('/admin').status_code, 200)
                self.assertEqual(owner.get('/api/admin/status').status_code, 200)
                user = next(u for u in owner.get('/api/account/users').json()['users'] if u['email']=='member@example.com')
                self.assertEqual(owner.put(f"/api/account/users/{user['id']}", json={'status':'approved'}).status_code, 200)
                self.assertEqual(member.get('/admin').status_code, 403)
                self.assertEqual(member.get('/api/admin/status').json()['code'], 'admin_required')
                self.assertEqual(member.post('/api/admin/disconnect').json()['code'], 'admin_required')
                self.assertEqual(owner.post('/api/admin/disconnect', headers={'Origin':'https://other.example.com'}).json()['code'], 'invalid_origin')
                with patch.object(app.state.auth, 'disconnect') as disconnect:
                    self.assertEqual(owner.post('/api/admin/disconnect').status_code, 200)
                    disconnect.assert_awaited_once()

    def test_secondary_origin_requires_accounts(self):
        with tempfile.TemporaryDirectory() as state, patch.dict(os.environ, {
            'VOICEPAD_ACCOUNTS': '0', 'VOICEPAD_SECONDARY_ORIGIN': 'https://pilot.example.com',
        }, clear=True):
            with self.assertRaises(ValueError):
                create_app(state_dir=state)
