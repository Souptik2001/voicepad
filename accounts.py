"""Approval-gated accounts; SQLite stores only digests of credentials."""
import asyncio
import base64
from contextlib import contextmanager
import hashlib
import hmac
import json

import re
import secrets
import sqlite3
import time

from fastapi import Request
from fastapi.responses import JSONResponse, RedirectResponse

from account_config import MailDeliveryError, valid_email

COOKIE = 'voicepad_session'
SCHEMA = '''
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tokens(id TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, user_id TEXT NOT NULL REFERENCES users(id), kind TEXT NOT NULL, name TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS token_user ON tokens(user_id,kind);
CREATE TABLE IF NOT EXISTS codes(email TEXT PRIMARY KEY, digest TEXT NOT NULL, expires INTEGER NOT NULL, tries INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS budget(action TEXT NOT NULL, subject TEXT NOT NULL, stamp INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS budget_lookup ON budget(action,subject,stamp);
CREATE INDEX IF NOT EXISTS budget_stamp ON budget(stamp);
CREATE TABLE IF NOT EXISTS devices(digest TEXT PRIMARY KEY, user_code TEXT UNIQUE NOT NULL, challenge TEXT NOT NULL, expires INTEGER NOT NULL, user_id TEXT REFERENCES users(id));
'''
PUBLIC = {('GET','config'),('POST','code'),('POST','verify'),('POST','device/start'),('POST','device/token')}
PAGES = {'/', '/profiles', '/usage', '/admin'}


def reply(status, code, message):
    return JSONResponse({'code':code, 'error':message}, status)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def valid(value, pattern):
    return isinstance(value, str) and bool(re.fullmatch(pattern,value))


class Accounts:
    def __init__(self, root, config, base_path):
        if not config.admin_email or not config.mailer:
            raise ValueError('Account mode requires the administrator email and complete Resend configuration.')
        self.admin = config.admin_email.lower()
        self.mailer = config.mailer
        self.otp_secret = hmac.digest(config.mailer.api_key.encode(), b'voicepad-email-code-v1', 'sha256')
        self.base = base_path

        root.mkdir(parents=True, exist_ok=True)
        self.path = root / 'accounts.sqlite3'
        self.path.touch(mode=0o600,exist_ok=True)
        with self.db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=2)
        db.row_factory = sqlite3.Row
        try:
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def account(self, row):
        admin = row['email'] == self.admin
        return {'id':row['user_id'] if 'user_id' in row.keys() else row['id'], 'email':row['email'],
                'admin':admin, 'status':'approved' if admin else row['status']}

    def authenticate(self, request):
        header = request.headers.get('authorization')
        raw = header[7:] if header and header.startswith('Bearer ') else (request.cookies.get(COOKIE) if header is None else None)
        if not valid(raw,r'vp[wdk]_[A-Za-z0-9_-]{43}'):
            return None
        with self.db() as db:
            row = db.execute('SELECT tokens.*, users.email, users.status FROM tokens JOIN users ON users.id=tokens.user_id WHERE digest=? AND expires>?', (digest(raw),int(time.time()))).fetchone()
        if not row or (row['kind']=='web') != (header is None):
            return None
        return {**self.account(row),'kind':row['kind'],'token_id':row['id']}

    def budget(self, db, action, limits, now):
        db.execute('DELETE FROM budget WHERE stamp<=?',(now-86400,))
        for subject, seconds, maximum in limits:
            count = db.execute('SELECT count(*) FROM budget WHERE action=? AND subject=? AND stamp>?',(action,subject,now-seconds)).fetchone()[0]
            if count >= maximum:
                return False
        for subject in {x[0] for x in limits}:
            db.execute('INSERT INTO budget VALUES (?,?,?)',(action,subject,now))
        return True

    def token(self, db, owner, kind, name, lifespan, now):
        id = secrets.token_hex(16)
        value = 'vp'+{'web':'w','device':'d','key':'k'}[kind]+'_'+secrets.token_urlsafe(32)
        db.execute('DELETE FROM tokens WHERE expires<=?',(now,))
        if kind != 'key':
            db.execute('DELETE FROM tokens WHERE id IN (SELECT id FROM tokens WHERE user_id=? AND kind=? ORDER BY expires DESC,id DESC LIMIT -1 OFFSET 9)',(owner,kind))
        db.execute('INSERT INTO tokens VALUES (?,?,?,?,?,?)',(id,digest(value),owner,kind,name,now+lifespan))
        return {'id':id,'name':name,'expires':now+lifespan,'token':value}

    def code_digest(self,email,code):
        return hmac.new(self.otp_secret,(email+'\0'+code).encode(),'sha256').hexdigest()

    async def dispatch(self, request: Request, operation):
        method = request.method
        cookie_path = request.state.account_base or '/'
        if (method,operation)==('GET','config'):
            return JSONResponse({'enabled':True})
        user = request.state.account
        if (method,operation) not in PUBLIC:
            if not user:
                return reply(401,'sign_in_required','Sign in to Voicepad.')
            if operation=='logout' and method=='POST' and user['kind'] in ('web','device'):
                with self.db() as db:
                    db.execute('DELETE FROM tokens WHERE id=?',(user['token_id'],))
                response = JSONResponse({'ok':True})
                if user['kind']=='web':
                    response.delete_cookie(COOKIE,path=cookie_path,secure=True,httponly=True,samesite='strict')
                return response
            if user['kind'] != 'web':
                return reply(403,'browser_required','Use your browser session.')
            if operation=='session' and method=='GET':
                return JSONResponse({k:user[k] for k in ('email','status','admin')})
            if user['status'] != 'approved':
                return reply(403,'approval_required','An administrator must approve access.')
            if (operation=='users' or operation.startswith('users/')) and not user['admin']:
                return reply(403,'admin_required','Administrator access required.')
        data = {}
        if method in ('POST','PUT'):
            try:
                body = bytearray()
                async with asyncio.timeout(5):
                    async for chunk in request.stream():
                        if len(body)+len(chunk)>2048:
                            return reply(413,'too_large','Account request is too large.')
                        body.extend(chunk)
                data = json.loads(body)
                if not isinstance(data,dict):
                    raise ValueError
            except (ValueError,RecursionError,TimeoutError):
                return reply(400,'invalid_input','Invalid account request.')
        now = int(time.time())
        if operation in ('code','verify') and method=='POST':
            email_value = data.get('email')
            email = email_value.strip().lower() if isinstance(email_value,str) else ''
            if not valid_email(email):
                return reply(422,'invalid_email','Enter a valid email address.')
            if operation=='code':
                with self.db() as db:
                    if not self.budget(db,'mail',[('*',60,12),('*',86400,90),(email,60,1),(email,86400,8)],now):
                        return reply(429,'rate_limit','Please wait before requesting another code.')
                    code = f'{secrets.randbelow(1_000_000):06d}'
                    hashed = self.code_digest(email,code)
                    db.execute('DELETE FROM codes WHERE expires<=?',(now,))
                    db.execute('INSERT OR REPLACE INTO codes VALUES (?,?,?,0)',(email,hashed,now+600))
                try:
                    await self.mailer.send_code(email,code)
                except MailDeliveryError:
                    with self.db() as db:
                        db.execute('DELETE FROM codes WHERE email=? AND digest=?',(email,hashed))
                    return reply(503,'mail_unavailable','Email could not be sent. Try again later.')
                return JSONResponse({'ok':True})
            code = data.get('code')
            if not valid(code,r'[0-9]{6}'):
                return reply(422,'invalid_code','Enter the six-digit code from your email.')
            with self.db() as db:
                if not self.budget(db,'verify',[('*',60,90),(email,600,20)],now):
                    return reply(429,'rate_limit','Please wait before trying again.')
                code_row = db.execute('SELECT * FROM codes WHERE email=? AND expires>? AND tries<5',(email,now)).fetchone()
                if not code_row or not hmac.compare_digest(code_row['digest'], self.code_digest(email,code)):
                    db.execute('UPDATE codes SET tries=tries+1 WHERE email=? AND tries<5',(email,))
                    return reply(401,'invalid_code','The code is invalid or expired.')
                db.execute('DELETE FROM codes WHERE email=?',(email,))
                db.execute('INSERT OR IGNORE INTO users VALUES (?,?,?)',(secrets.token_hex(16),email,'pending'))
                account = self.account(db.execute('SELECT * FROM users WHERE email=?',(email,)).fetchone())
                old = request.cookies.get(COOKIE,'')
                if valid(old,r'vpw_[A-Za-z0-9_-]{43}'):
                    db.execute('DELETE FROM tokens WHERE digest=? AND kind=?',(digest(old),'web'))
                session = self.token(db,account['id'],'web','Browser',86400*14,now)
            response = JSONResponse({k:account[k] for k in ('email','status','admin')})
            response.set_cookie(COOKIE,session['token'],max_age=86400*14,path=cookie_path,secure=True,httponly=True,samesite='strict')
            return response
        if operation.startswith('device/') and method=='POST':
            return self.device(operation,data,user,now)
        with self.db() as db:
            if operation=='users' and method=='GET':
                people = [self.account(r) for r in db.execute('SELECT * FROM users ORDER BY email LIMIT 10000')]
                return JSONResponse({'users':people})
            if operation.startswith('users/') and method=='PUT':
                state = data.get('status')
                if state not in ('pending','approved','suspended'):
                    return reply(422,'invalid_status','Choose a supported account status.')
                id = operation.split('/',1)[1]
                row = db.execute('SELECT * FROM users WHERE id=?',(id,)).fetchone()
                if not row or row['email']==self.admin:
                    return reply(404,'user_not_found','User not found or is the configured administrator.')
                db.execute('UPDATE users SET status=? WHERE id=?',(state,id))
                if state != 'approved':
                    db.execute("DELETE FROM tokens WHERE user_id=? AND kind!='web'",(id,))
                    db.execute('DELETE FROM devices WHERE user_id=?',(id,))
                return JSONResponse({**self.account(row),'status':state})
            if operation=='keys' and method=='GET':
                return JSONResponse({'keys':[dict(r) for r in db.execute("SELECT id,name,expires FROM tokens WHERE user_id=? AND kind='key' AND expires>? ORDER BY expires DESC",(user['id'],now))]})
            if operation=='keys' and method=='POST':
                name = data.get('name')
                if not isinstance(name,str) or not re.fullmatch(r'[^\x00-\x1f\x7f]{1,60}',name) or not name.strip():
                    return reply(422,'invalid_name','Enter a key name of up to 60 characters.')
                if db.execute("SELECT count(*) FROM tokens WHERE user_id=? AND kind='key' AND expires>?",(user['id'],now)).fetchone()[0]>=10:
                    return reply(409,'key_limit','Revoke a key before creating another.')
                return JSONResponse(self.token(db,user['id'],'key',name.strip(),86400*90,now))
            if operation.startswith('keys/') and method=='DELETE':
                count = db.execute("DELETE FROM tokens WHERE id=? AND user_id=? AND kind='key'",(operation.split('/',1)[1],user['id'])).rowcount
                return JSONResponse({'ok':True}) if count else reply(404,'key_not_found','Key not found.')
        return reply(404,'not_found','Account action not found.')

    def device(self, operation, data, user, now):
        with self.db() as db:
            if operation=='device/start':
                challenge = data.get('challenge')
                if not valid(challenge,r'[A-Za-z0-9_-]{43}'):
                    return reply(422,'invalid_challenge','Invalid device challenge.')
                if not self.budget(db,'device-start',[('*',60,40)],now):
                    return reply(429,'rate_limit','Try again shortly.')
                db.execute('DELETE FROM devices WHERE expires<=?',(now,))
                raw = secrets.token_urlsafe(32)
                code = secrets.token_hex(5).upper()
                db.execute('INSERT INTO devices VALUES (?,?,?,?,NULL)',(digest(raw),code,challenge,now+600))
                return JSONResponse({'device_code':raw,'user_code':code,'expires_in':600,'interval':3})
            if operation=='device/approve':
                code = data.get('user_code')
                if not valid(code,r'[A-F0-9]{10}'):
                    return reply(422,'invalid_device','Invalid device code.')
                if not self.budget(db,'device-approve',[(user['id'],60,10)],now):
                    return reply(429,'rate_limit','Try again shortly.')
                count=db.execute('UPDATE devices SET user_id=? WHERE user_code=? AND expires>? AND user_id IS NULL',(user['id'],code,now)).rowcount
                return JSONResponse({'ok':True}) if count else reply(410,'device_expired','Device request expired or was already used.')
            if operation=='device/token':
                raw, verifier = data.get('device_code'), data.get('verifier')
                if not valid(raw,r'[A-Za-z0-9_-]{43}') or not valid(verifier,r'[A-Za-z0-9._~-]{43,128}'):
                    return reply(422,'invalid_device','Invalid device code or verifier.')
                row = db.execute('SELECT devices.*,users.email,users.status FROM devices LEFT JOIN users ON users.id=devices.user_id WHERE digest=? AND expires>?',(digest(raw),now)).fetchone()
                if not row:
                    return reply(410,'device_expired','Start another sign-in on your Mac.')
                challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
                if not hmac.compare_digest(row['challenge'],challenge):
                    return reply(403,'invalid_device','Invalid device verifier.')
                if not row['user_id']:
                    return reply(409,'authorization_pending','Approve this Mac in your browser.')
                if row['status']!='approved' and row['email']!=self.admin:
                    return reply(403,'approval_required','Account is not approved.')
                db.execute('DELETE FROM devices WHERE digest=?',(digest(raw),))
                return JSONResponse(self.token(db,row['user_id'],'device','Mac',86400*30,now))
        return reply(404,'not_found','Account action not found.')

    def restriction(self, request):
        path = request.url.path
        base = request.state.account_base
        user = request.state.account
        if path.startswith('/api/account/'):
            return None
        if path.startswith('/api/'):
            if not user:
                return reply(401,'sign_in_required','Sign in to Voicepad.')
            if user['status']!='approved':
                return reply(403,'approval_required','An administrator must approve access.')
            if path.startswith('/api/admin/') and (not user['admin'] or user['kind']!='web'):
                return reply(403,'admin_required','Administrator browser session required.')
            if user['kind']!='web' and (request.method,path) not in {('GET','/api/profiles'),('POST','/api/transcribe'),('GET','/api/status')}:
                return reply(403,'browser_required','Use your browser session.')
        if path in PAGES:
            if not user or user['kind']!='web':
                return RedirectResponse(base+'/login',303)
            if user['status']!='approved':
                return RedirectResponse(base+'/account',303)
            if path=='/admin' and not user['admin']:
                return reply(403,'admin_required','Administrator access required.')
        return None

    def state_root(self, root, user):
        if user['admin']:
            return root
        directory = root / 'users' / user['id']
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        return directory
