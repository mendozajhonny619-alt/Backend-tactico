"""Single-owner portal. In-memory session state is intentionally not backed up."""
from collections import OrderedDict, deque
from dataclasses import dataclass
from hashlib import pbkdf2_hmac, sha256
import hmac
import os
import secrets
import time
from urllib.parse import urlsplit

ROUNDS = 600_000
COOKIE = '__Host-nexus_owner'
SESSION_SECONDS = 12 * 3600


def password_hash(password: str, salt: bytes | None = None) -> str:
    salt = salt if salt is not None else secrets.token_bytes(16)
    digest = pbkdf2_hmac('sha256', password.encode('utf-8'), salt, ROUNDS)
    return f'pbkdf2-sha256${ROUNDS}${salt.hex()}${digest.hex()}'


class Password:
    def __init__(self, encoded: str):
        try:
            name, rounds, salt, digest = encoded.split('$')
            self.salt, self.digest = bytes.fromhex(salt), bytes.fromhex(digest)
            if (name != 'pbkdf2-sha256' or rounds != str(ROUNDS)
                    or len(self.salt) != 16 or len(self.digest) != 32):
                raise ValueError
        except (TypeError, ValueError, AttributeError) as err:
            raise ValueError('Falta NEXUS_OWNER_PASSWORD_HASH válido. Genera uno con tools/cloud_owner_key.py.') from err

    def matches(self, password: str) -> bool:
        digest = pbkdf2_hmac('sha256', password.encode('utf-8'), self.salt, ROUNDS)
        return hmac.compare_digest(digest, self.digest)


@dataclass(frozen=True)
class PortalConfig:
    origin: str
    password: Password
    publish_matches: bool = False

    @property
    def host(self):
        return urlsplit(self.origin).netloc

    @classmethod
    def env(cls):
        raw = (os.getenv('NEXUS_PUBLIC_ORIGIN') or os.getenv('RENDER_EXTERNAL_URL') or '').strip().rstrip('/')
        u = urlsplit(raw)
        if (u.scheme != 'https' or not u.hostname or u.username is not None
                or u.password is not None or u.path or u.query or u.fragment):
            raise ValueError('Configura el origen HTTPS del servicio en NEXUS_PUBLIC_ORIGIN o RENDER_EXTERNAL_URL.')
        return cls('https://' + u.netloc.lower(), Password(os.getenv('NEXUS_OWNER_PASSWORD_HASH', '')),
                   os.getenv('NEXUS_PUBLIC_MATCHES', '') == 'true')


class Sessions:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.tokens = {}

    @staticmethod
    def key(token):
        return sha256(token.encode('ascii')).digest()

    def issue(self):
        self.prune()
        if len(self.tokens) >= 16:
            self.tokens.pop(next(iter(self.tokens)))
        token = secrets.token_urlsafe(32)
        self.tokens[self.key(token)] = self.clock() + SESSION_SECONDS
        return token

    def prune(self):
        now = self.clock()
        self.tokens = {key: expiry for key, expiry in self.tokens.items() if expiry > now}

    def valid(self, token):
        if not isinstance(token, str) or len(token) != 43 or not token.isascii():
            return False
        return self.tokens.get(self.key(token), 0) > self.clock()

    def revoke(self, token):
        if isinstance(token, str) and len(token) == 43 and token.isascii():
            self.tokens.pop(self.key(token), None)


class LoginBudget:
    """Bound CPU and retained keys even when client identifiers are unreliable."""
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.by_client = OrderedDict()
        self.total = deque()

    def allow(self, client):
        now = self.clock()
        while self.total and self.total[0] <= now - 60:
            self.total.popleft()
        if len(self.total) >= 30:
            return False
        attempts = self.by_client.setdefault(client, deque())
        self.by_client.move_to_end(client)
        if len(self.by_client) > 512:
            self.by_client.popitem(last=False)
        while attempts and attempts[0] <= now - 60:
            attempts.popleft()
        if len(attempts) >= 6:
            return False
        self.total.append(now)
        attempts.append(now)
        return True
