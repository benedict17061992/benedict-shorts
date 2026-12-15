"""Prepare a manual Instagram Trial. No publication endpoint is called."""
import contextlib
import hashlib
import json
from pathlib import Path
import queue
import re
import secrets
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

GRAPH = 'https://graph.facebook.com/v27.0/'
ACCOUNT = 'benedictplays'


def handler_for(path, route):
    class MP4(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_HEAD(self):
            self.serve(False)

        def do_GET(self):
            self.serve(True)

        def serve(self, body):
            if self.path.partition('?')[0] != route:
                self.send_error(404)
                return
            size = path.stat().st_size
            start, end = 0, size-1
            span = self.headers.get('Range')
            if span:
                match = re.fullmatch(r'bytes=(\d+)-(\d*)', span)
                if not match:
                    self.send_error(416)
                    return
                start = int(match[1])
                end = min(end, int(match[2] or end))
                if start > end:
                    self.send_error(416)
                    return
            self.send_response(206 if span else 200)
            self.send_header('Content-Type', 'video/mp4')
            self.send_header('Accept-Ranges', 'bytes')
            self.send_header('Cache-Control', 'private, no-store')
            self.send_header('Content-Length', str(end-start+1))
            if span:
                self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
            self.end_headers()
            if body:
                with path.open('rb') as src:
                    src.seek(start)
                    remaining = end-start+1
                    while remaining:
                        chunk = src.read(min(remaining, 262144))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
    return MP4


@contextlib.contextmanager
def temporary_url(path, binary):
    route = '/' + secrets.token_hex(32) + '.mp4'
    with ThreadingHTTPServer(('127.0.0.1', 0), handler_for(path, route)) as server:
        local = f'http://127.0.0.1:{server.server_port}'
        urls = queue.Queue()
        connected = threading.Event()
        with subprocess.Popen([str(binary), 'tunnel', '--no-autoupdate', '--protocol', 'http2',
                               '--url', local], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as proc:
            def read_log():
                for line in proc.stdout:
                    if b'Registered tunnel connection' in line:
                        connected.set()
                    match = re.search(rb'https://[a-z0-9-]+\.trycloudflare\.com\b', line)
                    if match:
                        urls.put(match[0].decode()+route)
                urls.put(None)
            threading.Thread(target=read_log,daemon=True).start()
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                url = urls.get(timeout=45)
                if not url:
                    raise RuntimeError('Túnel indisponível')
                if not connected.wait(35) or proc.poll() is not None:
                    raise RuntimeError('Cloudflare não confirmou a conexão')
                # Local DNS can fail for a new hostname even when Meta can fetch it.
                # Verify the local file server, then require FINISHED from Meta.
                with requests.get(local+route, headers={'Range':'bytes=0-0'},
                                  stream=True, timeout=5, allow_redirects=False) as r:
                    if (r.status_code!=206 or r.headers.get('Content-Range')!=f'bytes 0-0/{path.stat().st_size}'
                            or len(r.content)!=1):
                        raise RuntimeError('Falha de leitura do MP4 local')
                time.sleep(4)
                if proc.poll() is not None:
                    raise RuntimeError('Túnel encerrado')
                yield url
            finally:
                if proc.poll() is None:
                    proc.terminate()
                server.shutdown()


def graph(token, endpoint, payload=None, fields=None):
    try:
        response = requests.request('POST' if payload else 'GET', GRAPH+endpoint,
            headers={'Authorization':'Bearer '+token}, json=payload,
            params={'fields':fields} if fields else None, timeout=35, allow_redirects=False)
        data = response.json()
    except (requests.RequestException,ValueError):
        raise RuntimeError('Meta sem resposta válida. Confira o estado da operação.') from None
    if response.status_code != 200 or 'error' in data:
        error = data.get('error',{})
        raise RuntimeError(f"Meta HTTP {response.status_code}, código {error.get('code')}, subcódigo {error.get('error_subcode')}")
    return data


def prepare(token, ig, path, caption, binary, receipt):
    if not ig.isdigit() or graph(token,ig,fields='username').get('username')!=ACCOUNT:
        raise ValueError('Conta inesperada')
    if not path.is_file() or path.is_symlink() or path.suffix.lower()!='.mp4' or not caption.strip():
        raise ValueError('Confira o vídeo e a legenda')
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream,'sha256').hexdigest()
    with temporary_url(path,binary) as url:
        payload = dict(media_type='REELS',video_url=url,caption=caption,
                       trial_params={'graduation_strategy':'MANUAL'},share_to_feed=False)
        cid = graph(token,ig+'/media',payload)['id']
        if not cid.isdigit():
            raise ValueError('Contêiner inválido')
        job = dict(container=cid,account=ACCOUNT,sha256=digest,filename=path.name,
                   strategy='MANUAL',share_to_feed=False,caption=caption,ig=ig,published=False,created=time.time())
        receipt.write_text(json.dumps(job),encoding='utf8')
        for _ in range(40):
            status = graph(token,cid,fields='status_code').get('status_code')
            if status == 'FINISHED':
                job['status']=status
                receipt.write_text(json.dumps(job),encoding='utf8')
                return job
            if status!='IN_PROGRESS':
                raise RuntimeError(f'Processamento interrompido ({status})')
            time.sleep(6)
        raise TimeoutError('Tempo de processamento esgotado')


def credentials():
    token = (Path(__file__).resolve().parents[2]/'facebook_token.txt').read_text('utf-8-sig').strip()
    ig = graph(token,'me',fields='instagram_business_account')['instagram_business_account']['id']
    if not ig.isdigit() or graph(token,ig,fields='username').get('username')!=ACCOUNT:
        raise ValueError('Conta inesperada')
    return token, ig


def prepare_game(engine, gid, *, worker=False):
    g = engine.details(engine.game(gid))
    item = engine.state['games'][gid]
    if ((engine.busy and not worker) or item.get('state')!='generated' or not item.get('file')
            or engine.pair(g) in engine.published() or item.get('video') not in g['videos']
            or not all(g.get(k) for k in ('year','platform','publisher','developer'))):
        raise ValueError('Short indisponível ou ficha incompleta')
    token, ig = credentials()
    return prepare(token,ig,engine.output_path(item['file']),engine.caption(g),
                   engine.HOME/'cloudflared.exe',engine.HOME/f'trial-preview-{gid}.json')


if __name__=='__main__':
    import sys
    import engine
    result = prepare_game(engine,sys.argv[1])
    print(result['filename'],result['status'],'— sem publicação')
