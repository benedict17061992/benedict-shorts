"""Interactive one-time Google authorization. No credentials in the repository."""
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
import time
from urllib.parse import parse_qs, urlencode, urlsplit
import webbrowser
from drive_stage import call,SCOPE


def authorize(root):
    cfg=json.loads((root/'client.json').read_text('utf8'))['installed']
    state=secrets.token_urlsafe(32)
    verifier=secrets.token_urlsafe(64)
    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    class Handler(BaseHTTPRequestHandler):
        code=None
        def log_message(self,*args):pass
        def do_GET(self):
            q=parse_qs(urlsplit(self.path).query)
            if q.get('state')!=[state] or not q.get('code'):
                self.send_error(400)
                return
            Handler.code=q['code'][0]
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'Benedict Shorts - Pode fechar esta guia.')
    with HTTPServer(('127.0.0.1',0),Handler) as server:
        redirect=f'http://127.0.0.1:{server.server_port}/'
        query=dict(client_id=cfg['client_id'],redirect_uri=redirect,response_type='code',
                   scope=SCOPE,access_type='offline',state=state,code_challenge=challenge,
                   code_challenge_method='S256',prompt='consent',login_hint=(root/'account.txt').read_text('utf8').strip())
        webbrowser.open('https://accounts.google.com/o/oauth2/v2/auth?'+urlencode(query))
        server.timeout=2
        end=time.monotonic()+600
        while not Handler.code and time.monotonic()<end:server.handle_request()
        if not Handler.code:raise TimeoutError('Autorização pendente')
    result=call('POST','https://oauth2.googleapis.com/token',data=dict(client_id=cfg['client_id'],
        client_secret=cfg['client_secret'],code=Handler.code,code_verifier=verifier,
        redirect_uri=redirect,grant_type='authorization_code'))
    if result.get('scope')!=SCOPE:raise ValueError('Escopo inesperado')
    user=call('GET','https://www.googleapis.com/drive/v3/about',params={'fields':'user(emailAddress)'},
              headers={'Authorization':'Bearer '+result['access_token']})
    if user['user']['emailAddress']!=query['login_hint']:raise ValueError('Conta inesperada')
    (root/'refresh').write_text(result['refresh_token'],'utf8')
    print('Conta Benedict confirmada')


if __name__=='__main__':
    authorize(Path(os.environ['LOCALAPPDATA'])/'BenedictShortsEngine'/'drive-tools')
