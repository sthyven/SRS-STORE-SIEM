"""Google OpenID Connect transport; never logs provider responses or tokens."""
import base64
import hashlib
import json
import os
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from jose import jwt


def config():
    client = os.getenv('GOOGLE_CLIENT_ID', '').strip()
    secret = os.getenv('GOOGLE_CLIENT_SECRET', '').strip()
    origin = os.getenv('STORE_PUBLIC_ORIGIN', 'http://localhost:8001').rstrip('/')
    try:
        parsed = urlsplit(origin)
        loopback = parsed.hostname in ('localhost', '127.0.0.1')
        if (not client or not secret or parsed.scheme not in ('http', 'https') or
                (parsed.scheme == 'http' and not loopback) or not parsed.hostname or
                parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment):
            return None
    except ValueError:
        return None
    return client, secret, origin + '/api/auth/google/callback', parsed.scheme == 'https'


def authorization(settings, state, nonce, verifier):
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    return 'https://accounts.google.com/o/oauth2/v2/auth?' + urlencode(dict(
        client_id=settings[0], redirect_uri=settings[2], response_type='code', scope='openid email profile',
        state=state, nonce=nonce, code_challenge=challenge, code_challenge_method='S256', prompt='select_account'))


def fetch_json(url, data=None):
    content = urlencode(data).encode() if data is not None else None
    with urlopen(Request(url, data=content), timeout=8) as response:
        return json.loads(response.read(131073))


def exchange(settings, code, verifier, nonce):
    tokens = fetch_json('https://oauth2.googleapis.com/token', dict(
        client_id=settings[0], client_secret=settings[1], redirect_uri=settings[2],
        grant_type='authorization_code', code=code, code_verifier=verifier))
    keys = fetch_json('https://www.googleapis.com/oauth2/v3/certs')
    claims = jwt.decode(tokens['id_token'], keys, algorithms=['RS256'], audience=settings[0],
                        issuer=('https://accounts.google.com', 'accounts.google.com'),
                        options={'require_exp': True, 'require_iat': True, 'require_sub': True, 'require_aud': True})
    if (claims.get('nonce') != nonce or claims.get('email_verified') is not True or
            not isinstance(claims.get('email'), str) or claims.get('azp', settings[0]) != settings[0]):
        raise ValueError('Invalid Google identity')
    return claims
