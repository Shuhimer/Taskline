"""Taskline SSO providers. Custom modules are trusted server-side code."""
import importlib
import inspect
import os
import re
import secrets
from urllib.parse import urlsplit

from authlib.integrations.starlette_client import OAuth
from fastapi import HTTPException
from starlette.responses import RedirectResponse


def auth_mode():
    mode = os.getenv('TASKLINE_AUTH_MODE', 'local').strip().lower()
    if mode not in {'local', 'oidc', 'custom'}:
        raise ValueError('TASKLINE_AUTH_MODE must be local, oidc, or custom')
    return mode


def required(name):
    value = os.getenv(name, '').strip()
    if not value:
        raise ValueError(f'{name} is required')
    return value


def safe_url(value, name, *, allow_local=True):
    url = urlsplit(value)
    if (url.scheme != 'https' and not (allow_local and url.scheme == 'http' and url.hostname in ('localhost', '127.0.0.1', '::1'))) or not url.hostname or url.username or url.password or url.fragment:
        raise ValueError(f'{name} must be an HTTPS URL (HTTP allowed only for localhost)')
    return value


def load_provider():
    mode = auth_mode()
    if mode == 'local':
        return None
    secret = required('TASKLINE_SSO_SESSION_SECRET')
    if len(secret) < 32:
        raise ValueError('TASKLINE_SSO_SESSION_SECRET must be at least 32 characters')
    redirect_uri = safe_url(required('TASKLINE_OIDC_REDIRECT_URI'), 'TASKLINE_OIDC_REDIRECT_URI')
    if mode == 'custom':
        module = importlib.import_module(required('TASKLINE_CUSTOM_AUTH_MODULE'))
        provider = module.create_provider()
        if not all(inspect.iscoroutinefunction(getattr(provider, name, None)) for name in ('start', 'callback')):
            raise ValueError('Custom provider must implement async start and callback')
        return CustomProvider(provider, redirect_uri)
    issuer = safe_url(required('TASKLINE_OIDC_ISSUER'), 'TASKLINE_OIDC_ISSUER')
    if urlsplit(issuer).query:
        raise ValueError('TASKLINE_OIDC_ISSUER cannot contain a query')
    client_id = required('TASKLINE_OIDC_CLIENT_ID')
    client_secret = required('TASKLINE_OIDC_CLIENT_SECRET')
    oauth = OAuth()
    oauth.register('oidc', client_id=client_id, client_secret=client_secret,
                   server_metadata_url=issuer.rstrip('/')+'/.well-known/openid-configuration',
                   client_kwargs={'scope': 'openid profile email', 'code_challenge_method': 'S256'})
    return OIDCProvider(oauth.create_client('oidc'), issuer, redirect_uri)


def identity(value):
    if not isinstance(value, dict):
        raise ValueError('Provider returned an invalid identity')
    result = {}
    for key, limit in [('issuer', 2048), ('subject', 255), ('name', 120), ('email', 254)]:
        item = value.get(key)
        if not isinstance(item, str) or not item.strip() or len(item.strip()) > limit or any(ord(c) < 32 for c in item):
            raise ValueError('Provider returned an invalid identity')
        result[key] = item.strip()
    result['email'] = result['email'].lower()
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', result['email']):
        raise ValueError('Provider returned an invalid email')
    return result


class OIDCProvider:
    def __init__(self, client, issuer, redirect_uri):
        self.client, self.issuer, self.redirect_uri = client, issuer, redirect_uri

    async def check_metadata(self):
        metadata = await self.client.load_server_metadata()
        if metadata.get('issuer') != self.issuer:
            raise ValueError('OIDC discovery issuer does not match configured issuer')
        local_issuer = urlsplit(self.issuer).hostname in ('localhost', '127.0.0.1', '::1')
        for key in ('authorization_endpoint', 'token_endpoint', 'jwks_uri'):
            safe_url(metadata.get(key, ''), key, allow_local=local_issuer)
        allowed = {'RS256', 'RS384', 'RS512', 'PS256', 'PS384', 'PS512', 'ES256', 'ES384', 'ES512', 'EdDSA'}
        algorithms = metadata.get('id_token_signing_alg_values_supported') or ['RS256']
        metadata['id_token_signing_alg_values_supported'] = [alg for alg in algorithms if alg in allowed]
        if not metadata['id_token_signing_alg_values_supported']:
            raise ValueError('No safe OIDC signing algorithm advertised')

    async def start(self, request):
        await self.check_metadata()
        return await self.client.authorize_redirect(request, self.redirect_uri)

    async def callback(self, request):
        await self.check_metadata()
        state = request.query_params.get('state', '')
        state_data = await self.client.framework.get_state_data(request.session, state)
        expected_nonce = state_data.get('nonce') if state_data else None
        token = await self.client.authorize_access_token(request, leeway=0)
        claims = token.get('userinfo')
        if (not token.get('id_token') or not claims or not expected_nonce or
                not isinstance(claims.get('nonce'), str) or
                not secrets.compare_digest(claims['nonce'], expected_nonce) or
                claims.get('iss') != self.issuer or claims.get('email_verified') is not True):
            raise ValueError('OIDC ID token must include a verified email')
        return identity({'issuer': claims.get('iss'), 'subject': claims.get('sub'),
                         'name': claims.get('name'), 'email': claims.get('email')})


class CustomProvider:
    def __init__(self, provider, redirect_uri):
        self.provider, self.redirect_uri = provider, redirect_uri

    async def start(self, request):
        state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        request.session['taskline_sso'] = {'state': state, 'nonce': nonce}
        target = await self.provider.start(request, self.redirect_uri, state, nonce)
        safe_url(target, 'custom provider redirect')
        return RedirectResponse(target, status_code=302)

    async def callback(self, request):
        transaction = request.session.pop('taskline_sso', None)
        state = request.query_params.get('state', '')
        if not transaction or not state or not secrets.compare_digest(state, transaction['state']):
            raise ValueError('SSO state mismatch')
        return identity(await self.provider.callback(request, self.redirect_uri, transaction['state'], transaction['nonce']))
