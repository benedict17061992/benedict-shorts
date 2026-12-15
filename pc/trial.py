"""Prepare a manual Instagram Trial. No publication endpoint is called."""
import atexit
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


class TransportError(RuntimeError):
    pass


class RateLimited(TransportError):
    pass


def handler_for(fixed_path, fixed_route):
    class MP4(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_HEAD(self):
            self.serve(False)

        def do_GET(self):
            self.serve(True)

        def serve(self, body):
            item=(fixed_path,fixed_route) if fixed_path is not None else self.server.active
            if not item:
                self.send_error(404)
                return
            path,route=item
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
                stats=getattr(self.server,'transfer',None)
                if stats is not None:stats['requests']+=1
                with path.open('rb') as src:
                    src.seek(start)
                    remaining = end-start+1
                    while remaining:
                        chunk = src.read(min(remaining, 262144))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
                        if stats is not None:stats['bytes']+=len(chunk)
    return MP4


def public_probe(path,url):
    # The notebook and Meta may use different DNS resolvers. A failed local
    # request alone must not disqualify the file.
    with path.open('rb') as f:expected=f.read(32)
    try:
        with requests.get(url,headers={'Range':'bytes=0-31','Accept-Encoding':'identity'},
                          timeout=8,stream=True,allow_redirects=False) as response:
            if response.status_code in (200,206) and response.raw.read(32)==expected:
                return 'ok'
            return 'HTTP '+str(response.status_code)
    except requests.RequestException as exc:
        return 'DNS' if 'getaddrinfo' in str(exc) or 'NameResolutionError' in str(exc) else type(exc).__name__


class SharedTunnel:
    def __init__(self):
        self.lock=threading.Lock()
        self.proc=None
        self.server=None
        self.url=None
        self.failures=0

    def close(self):
        if self.server:
            self.server.active=None
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:self.proc.kill()
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        self.server=self.proc=self.url=None
        self.failures=0

    def connect(self,binary):
        if self.proc and self.proc.poll() is None and self.url:return
        self.close()
        server=self.server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(None,None))
        server.active=None
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.local=f'http://127.0.0.1:{server.server_port}'
        events=queue.Queue()
        try:
            proc=self.proc=subprocess.Popen([str(binary),'tunnel','--no-autoupdate','--protocol','http2',
                '--url',self.local],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            def read_log():
                url=None
                registered=False
                notified=False
                with proc.stdout:
                    for line in proc.stdout:
                        if notified:continue
                        if re.search(rb'\b429\b|too many requests',line,re.I):
                            events.put(RateLimited('Cloudflare 429 · limite de túneis'))
                            notified=True
                            continue
                        match=re.search(rb'https://[a-z0-9-]+\.trycloudflare\.com\b',line)
                        if match:url=match[0].decode()
                        if b'Registered tunnel connection' in line:registered=True
                        if url and registered:
                            events.put(url)
                            notified=True
                if not notified:events.put(TransportError('Túnel indisponível'))
            threading.Thread(target=read_log,daemon=True).start()
            try:result=events.get(timeout=60)
            except queue.Empty:raise TransportError('Cloudflare sem resposta') from None
            if isinstance(result,Exception):raise result
            self.url=result
            time.sleep(15)
        except Exception:
            self.close()
            raise

    @contextlib.contextmanager
    def serve(self,path,binary):
        with self.lock:
            self.connect(binary)
            route='/'+secrets.token_hex(32)+'.mp4'
            self.server.transfer=None
            self.server.active=(path,route)
            try:
                with requests.get(self.local+route,headers={'Range':'bytes=0-0'},
                                  stream=True,timeout=5,allow_redirects=False) as r:
                    if (r.status_code!=206 or r.headers.get('Content-Range')!=f'bytes 0-0/{path.stat().st_size}'
                            or len(r.content)!=1):
                        raise RuntimeError('Falha de leitura do MP4 local')
                if self.proc.poll() is not None:raise TransportError('Túnel encerrado')
                probe=public_probe(path,self.url+route)
                for delay in (12,25,45):
                    if probe=='ok':break
                    time.sleep(delay)
                    probe=public_probe(path,self.url+route)
                self.server.transfer={'probe':probe,'requests':0,'bytes':0}
                yield self.url+route
                self.failures=0
            except TransportError:
                self.failures+=1
                raise
            finally:
                self.server.active=None
                self.server.transfer=None
                if self.failures>=3 or self.proc.poll() is not None:self.close()


_shared=SharedTunnel()
atexit.register(_shared.close)
temporary_url=_shared.serve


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
        # Retry only preparation, never publication. Reuse the same live URL.
        for attempt in range(2):
            cid = graph(token,ig+'/media',payload)['id']
            if not cid.isdigit():raise ValueError('Contêiner inválido')
            job = dict(container=cid,account=ACCOUNT,sha256=digest,filename=path.name,
                       strategy='MANUAL',share_to_feed=False,caption=caption,ig=ig,published=False,created=time.time())
            transfer=getattr(_shared.server,'transfer',None)
            if transfer is not None:job['transfer']=transfer
            receipt.write_text(json.dumps(job),encoding='utf8')
            for _ in range(40):
                info=graph(token,cid,fields='status_code,status')
                status=info.get('status_code')
                if status=='FINISHED':
                    job['status']=status
                    receipt.write_text(json.dumps(job),encoding='utf8')
                    return job
                if status=='ERROR' and '2207077' in str(info.get('status')):
                    receipt.write_text(json.dumps(job),encoding='utf8')
                    if attempt:
                        if transfer is not None and not transfer['requests']:
                            raise TransportError('Sem pedido de download · teste externo '+transfer['probe'])
                        raise TransportError('Meta 2207077 · falha no envio')
                    time.sleep(30)
                    break
                if status!='IN_PROGRESS':raise RuntimeError(f'Processamento interrompido ({status})')
                time.sleep(6)
            else:raise TransportError('Tempo de processamento esgotado')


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
