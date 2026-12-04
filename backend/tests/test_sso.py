import os
import time
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

from authlib.jose import JsonWebKey, jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives import serialization
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware

from backend import sso


class SSOTest(unittest.TestCase):
    def test_startup_validation(self):
        with patch.dict(os.environ, {'TASKLINE_AUTH_MODE': 'invalid'}, clear=True):
            with self.assertRaises(ValueError): sso.load_provider()
        with patch.dict(os.environ, {'TASKLINE_AUTH_MODE': 'oidc'}, clear=True):
            with self.assertRaises(ValueError): sso.load_provider()
        with patch.dict(os.environ, {'TASKLINE_AUTH_MODE': 'custom', 'TASKLINE_SSO_SESSION_SECRET': 'x'*32,
                                     'TASKLINE_OIDC_REDIRECT_URI': 'https://app.example/api/auth/sso/callback',
                                     'TASKLINE_CUSTOM_AUTH_MODULE': 'missing_sso_module'}, clear=True):
            with self.assertRaises(ModuleNotFoundError): sso.load_provider()

    def test_oidc_real_signed_token_and_state_nonce(self):
        env = {'TASKLINE_AUTH_MODE': 'oidc', 'TASKLINE_SSO_SESSION_SECRET': 's'*32,
               'TASKLINE_OIDC_REDIRECT_URI': 'https://app.example/api/auth/sso/callback',
               'TASKLINE_OIDC_ISSUER': 'https://issuer.example', 'TASKLINE_OIDC_CLIENT_ID': 'client',
               'TASKLINE_OIDC_CLIENT_SECRET': 'secret'}
        with patch.dict(os.environ, env, clear=True): provider = sso.load_provider()
        private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        key = JsonWebKey.import_key(private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()), {'kid': 'one'})
        public = key.as_dict(is_private=False)
        metadata = {'issuer':'https://issuer.example', 'authorization_endpoint':'https://issuer.example/authorize',
                    'token_endpoint':'https://issuer.example/token', 'jwks_uri':'https://issuer.example/jwks',
                    'id_token_signing_alg_values_supported':['RS256']}
        provider.client.load_server_metadata = AsyncMock(return_value=metadata)
        provider.client.fetch_jwk_set = AsyncMock(return_value={'keys':[public]})
        app = FastAPI()
        app.add_middleware(SessionMiddleware, secret_key='s' * 32)
        @app.get('/start')
        async def start(request: Request): return await provider.start(request)
        @app.get('/callback')
        async def callback(request: Request):
            try: return await provider.callback(request)
            except Exception: return {'error': True}
        def token(expected_nonce, **overrides):
            now = int(time.time())
            payload = {'iss':'https://issuer.example','sub':'subject-1','aud':'client','iat':now,'exp':now+300,
                       'nonce':expected_nonce,'email':'alex@example.test','email_verified':True,'name':'Alex'}
            payload.update(overrides)
            return {'id_token':jwt.encode({'alg':'RS256','kid':'one'},payload,key).decode()}
        with TestClient(app) as client:
            def begin():
                r = client.get('/start', follow_redirects=False)
                q = parse_qs(urlsplit(r.headers['location']).query)
                self.assertEqual(q['code_challenge_method'], ['S256'])
                return q['state'][0], q['nonce'][0]
            state, nonce = begin()
            provider.client.fetch_access_token = AsyncMock(return_value=token(nonce))
            result=client.get('/callback',params={'state':state,'code':'code'}).json()
            self.assertEqual(result['subject'],'subject-1')
            self.assertEqual(client.get('/callback',params={'state':state,'code':'code'}).json(),{'error':True})
            for changes in ({'nonce':'wrong'},{'nonce':'wrong','nonce_supported':False},{'aud':'other'},{'iss':'https://bad.example'}, {'exp':int(time.time())-10},{'email_verified':False}):
                state, nonce = begin()
                provider.client.fetch_access_token = AsyncMock(return_value=token(nonce, **changes))
                self.assertEqual(client.get('/callback',params={'state':state,'code':'code'}).json(),{'error':True})
            state, nonce = begin()
            provider.client.fetch_access_token = AsyncMock(return_value=token(nonce))
            self.assertEqual(client.get('/callback',params={'state':'wrong','code':'code'}).json(),{'error':True})
            state, nonce = begin()
            attacker = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            attacker_key = JsonWebKey.import_key(attacker.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption()), {'kid': 'one'})
            now = int(time.time())
            forged = jwt.encode({'alg': 'RS256', 'kid': 'one'}, {
                'iss': 'https://issuer.example', 'sub': 'subject-1', 'aud': 'client',
                'iat': now, 'exp': now + 300, 'nonce': nonce, 'name': 'Alex',
                'email': 'alex@example.test', 'email_verified': True}, attacker_key).decode()
            provider.client.fetch_access_token = AsyncMock(return_value={'id_token': forged})
            self.assertEqual(client.get('/callback', params={'state': state, 'code': 'code'}).json(), {'error': True})
            state, nonce = begin()
            provider.client.authorize_access_token = AsyncMock(return_value={
                'userinfo': {'iss': 'https://issuer.example', 'sub': 'subject-1',
                             'nonce': nonce, 'email': 'alex@example.test',
                             'email_verified': True, 'name': 'Alex'}})
            self.assertEqual(client.get('/callback', params={'state': state, 'code': 'code'}).json(), {'error': True})

    def test_metadata_rejects_unsafe_algorithms(self):
        import asyncio
        client = type('Client', (), {})()
        client.load_server_metadata = AsyncMock(return_value={
            'issuer': 'https://issuer.example',
            'authorization_endpoint': 'https://issuer.example/auth',
            'token_endpoint': 'https://issuer.example/token',
            'jwks_uri': 'https://issuer.example/keys',
            'id_token_signing_alg_values_supported': ['none', 'HS256'],
        })
        provider = sso.OIDCProvider(client, 'https://issuer.example', 'https://app.example/callback')
        with self.assertRaises(ValueError):
            asyncio.run(provider.check_metadata())

    def test_custom_state_and_identity_validation(self):
        class Provider:
            async def start(self, request, redirect_uri, state, nonce): return 'https://issuer.example/login?state='+state
            async def callback(self, request, redirect_uri, state, nonce):
                return {'issuer':'custom','subject':'one','name':'Alex','email':'Alex@example.test'}
        provider=sso.CustomProvider(Provider(), 'https://app.example/callback')
        app = FastAPI()
        app.add_middleware(SessionMiddleware, secret_key='s' * 32)
        @app.get('/start')
        async def start(request: Request):return await provider.start(request)
        @app.get('/callback')
        async def callback(request: Request):
            try:return await provider.callback(request)
            except Exception:return {'error':True}
        with TestClient(app) as client:
            result = client.get('/start', follow_redirects=False)
            state = parse_qs(urlsplit(result.headers['location']).query)['state'][0]
            self.assertEqual(client.get('/callback',params={'state':state}).json()['email'],'alex@example.test')
            self.assertEqual(client.get('/callback',params={'state':state}).json(),{'error':True})


if __name__ == '__main__': unittest.main()
