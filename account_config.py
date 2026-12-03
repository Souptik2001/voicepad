"""Server-side configuration and email transport for Voicepad accounts."""
import os
import re
from dataclasses import dataclass, field

import httpx

_LOCAL = re.compile(r"[a-zA-Z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[a-zA-Z0-9!#$%&'*+/=?^_`{|}~-]+)*")
_DOMAIN = re.compile(r'(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}')


def valid_email(email):
    local, _, domain = email.rpartition('@')
    return len(email) <= 254 and len(local) <= 64 and bool(_LOCAL.fullmatch(local) and _DOMAIN.fullmatch(domain))


class MailDeliveryError(RuntimeError):
    """Mail provider did not confirm acceptance. Contains no provider payload."""


@dataclass(frozen=True)
class ResendMailer:
    api_key: str = field(repr=False)
    sender: str
    transport: httpx.AsyncBaseTransport | None = field(default=None, repr=False)

    async def send_code(self, email, code):
        if not valid_email(email) or not re.fullmatch(r'[0-9]{6}', code):
            raise ValueError('A valid recipient and six-digit code are required.')
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=8, follow_redirects=False, trust_env=False) as client:
                response = await client.post(
                    'https://api.resend.com/emails',
                    headers={'Authorization': f'Bearer {self.api_key}'},
                    json={
                        'from': self.sender,
                        'to': [email],
                        'subject': 'Your Voicepad sign-in code',
                        'text': f'Your Voicepad sign-in code is {code}.\n\nIf you did not request this code, ignore this email.',
                    },
                )
                response.raise_for_status()
                result = response.json()
                if isinstance(result, dict) and isinstance(result.get('id'), str) and result['id']:
                    return result['id']
        except (httpx.HTTPError, ValueError):
            pass
        raise MailDeliveryError('Resend did not confirm email acceptance.')


@dataclass(frozen=True)
class AccountConfig:
    admin_email: str | None
    mailer: ResendMailer | None

    @classmethod
    def from_environment(cls, transport=None):
        admin = os.environ.get('VOICEPAD_ADMIN_EMAIL', '').strip()
        if admin and not valid_email(admin):
            raise ValueError('VOICEPAD_ADMIN_EMAIL must be a single email address.')
        key = os.environ.get('RESEND_API_KEY', '').strip()
        sender = os.environ.get('RESEND_FROM', '').strip()
        if bool(key) != bool(sender):
            raise ValueError('RESEND_API_KEY and RESEND_FROM must both be set, or both left blank.')
        if not key:
            return cls(admin or None, None)
        if not re.fullmatch(r're_[a-zA-Z0-9_-]+', key):
            raise ValueError('RESEND_API_KEY is not a valid Resend key format.')
        display_mailbox = re.fullmatch(r'[^<>\x00-\x1f\x7f]+ <([^<>]+)>', sender)
        if not valid_email(display_mailbox[1] if display_mailbox else sender):
            raise ValueError('RESEND_FROM must specify one sender mailbox.')
        return cls(admin or None, ResendMailer(key, sender, transport))
