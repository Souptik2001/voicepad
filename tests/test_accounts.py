import json
import os
import re
import tempfile
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from app import create_app


class AccountsTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.mail = {}
        def deliver(request):
            data = json.loads(request.content)
            self.mail[data['to'][0]] = re.search(r'\b[0-9]{6}\b', data['text'])[0]
            return httpx.Response(200, json={'id':'fixture'})
        with patch.dict(os.environ, {'VOICEPAD_ACCOUNTS':'1', 'VOICEPAD_ADMIN_EMAIL':'owner@example.com',
            'RESEND_API_KEY':'re_fixture', 'RESEND_FROM':'login@example.com', 'VOICEPAD_BASE_PATH':'/voicepad'}):
            self.app = create_app(state_dir=self.directory.name, public_origin='https://voicepad.example.com',
                                  mail_transport=httpx.MockTransport(deliver))
        self.owner = self.client()
        self.user = self.client()

    def client(self):
        client = TestClient(self.app, base_url='https://voicepad.example.com', headers={'X-Requested-With':'voicepad'})
        self.addCleanup(client.close)
        return client

    def login(self, client, email):
        self.assertEqual(client.post('/api/account/code', json={'email':email}).status_code, 200)
        reply = client.post('/api/account/verify', json={'email':email,'code':self.mail[email]})
        self.assertEqual(reply.status_code,200,reply.text)
        return reply

    def test_approval_and_isolation(self):
        self.assertEqual(self.user.get('/api/profiles').status_code,401)
        self.assertEqual(self.user.get('/',follow_redirects=False).headers['Location'],'/voicepad/login')
        reply = self.login(self.owner, 'owner@example.com')
        self.assertTrue(reply.json()['admin'])
        self.assertIn('Secure',reply.headers['set-cookie'])
        self.assertIn('Path=/voicepad',reply.headers['set-cookie'])
        # TestClient bypasses Tailscale path stripping, so simulate only the stripped-cookie request.
        self.owner.cookies.set('voicepad_session', self.owner.cookies.get('voicepad_session',path='/voicepad'), path='/')
        self.owner.put('/api/profiles/1',json={'name':'Owner only','instructions':'test'})
        reply = self.login(self.user, 'test@example.com')
        self.assertEqual(reply.json()['status'],'pending')
        self.user.cookies.set('voicepad_session', self.user.cookies.get('voicepad_session',path='/voicepad'),path='/')
        self.assertEqual(self.user.post('/api/transcribe', content=b'').status_code,403)
        self.assertEqual(self.user.get('/api/admin/status').status_code,403)
        self.assertEqual(self.user.post('/api/account/keys',json={'name':'test'}).status_code,403)
        user = next(u for u in self.owner.get('/api/account/users').json()['users'] if u['email']=='test@example.com')
        self.assertEqual(self.owner.put(f"/api/account/users/{user['id']}",json={'status':'approved'}).status_code,200)
        self.assertNotIn('Owner only',self.user.get('/api/profiles').text)
        key = self.user.post('/api/account/keys',json={'name':'test'}).json()
        bearer = {'Authorization':'Bearer '+key['token']}
        self.assertEqual(self.client().get('/api/profiles',headers=bearer).status_code,200)
        self.assertEqual(self.client().get('/api/account/keys',headers=bearer).status_code,403)
        self.assertEqual(self.user.delete(f"/api/account/keys/{key['id']}").status_code,200)
        self.assertEqual(self.client().get('/api/profiles',headers=bearer).status_code,401)
        self.assertEqual(self.owner.put(f"/api/account/users/{user['id']}",json={'status':'suspended'}).status_code,200)
        self.assertEqual(self.user.get('/api/metrics').status_code,403)

    def test_otp_is_single_use_and_bounded(self):
        self.login(self.user, 'test@example.com')
        self.assertEqual(self.user.post('/api/account/verify',json={'email':'test@example.com','code':self.mail['test@example.com']}).status_code,401)
        self.assertEqual(self.user.post('/api/account/code',json={'email':'test@example.com'}).status_code,429)

    def test_legacy_path_on_shared_origin_does_not_serve_account_content(self):
        with patch.dict(os.environ, {'VOICEPAD_ACCOUNTS':'1', 'VOICEPAD_ADMIN_EMAIL':'owner@example.com',
            'RESEND_API_KEY':'re_fixture', 'RESEND_FROM':'login@example.com', 'VOICEPAD_BASE_PATH':'/voicepad',
            'VOICEPAD_LEGACY_REDIRECT_HOST':'voicepad.example.com'}):
            app = create_app(state_dir=self.directory.name,public_origin='https://voicepad.example.com:10443')
        with TestClient(app,base_url='https://voicepad.example.com') as browser:
            old = browser.get('/login',follow_redirects=False)
            self.assertEqual(old.headers['location'],'https://voicepad.example.com:10443/voicepad/')
            self.assertEqual(browser.get('/api/account/config').status_code,403)
        with TestClient(app,base_url='https://voicepad.example.com:10443') as browser:
            self.assertTrue(browser.get('/api/account/config').json()['enabled'])

    def test_device_requires_matching_verifier_and_explicit_approval(self):
        import base64, hashlib, secrets
        verifier = secrets.token_urlsafe(32)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        mac = self.client()
        start = mac.post('/api/account/device/start',json={'challenge':challenge}).json()
        data = {'device_code':start['device_code'], 'verifier':verifier}
        self.assertEqual(mac.post('/api/account/device/token',json=data).status_code,409)
        self.login(self.owner,'owner@example.com')
        self.owner.cookies.set('voicepad_session',self.owner.cookies.get('voicepad_session',path='/voicepad'),path='/')
        self.assertEqual(self.owner.post('/api/account/device/approve',json={'user_code':start['user_code']}).status_code,200)
        self.assertEqual(mac.post('/api/account/device/token',json={**data,'verifier':secrets.token_urlsafe(32)}).status_code,403)
        token = mac.post('/api/account/device/token',json=data).json()['token']
        self.assertEqual(mac.post('/api/account/device/token',json=data).status_code,410)
        headers = {'Authorization':'Bearer '+token}
        self.assertEqual(mac.get('/api/profiles',headers=headers).status_code,200)
        self.assertEqual(mac.get('/api/admin/status',headers=headers).status_code,403)
        self.assertEqual(mac.post('/api/account/logout',headers=headers).status_code,200)
        self.assertEqual(mac.get('/api/profiles',headers=headers).status_code,401)
