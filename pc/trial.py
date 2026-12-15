"""Prepare a manual Instagram Trial. No publication endpoint is called."""
import contextlib
import hashlib
import json
from pathlib import Path
import threading
import time

import requests

GRAPH = 'https://graph.facebook.com/v27.0/'
ACCOUNT = 'benedictplays'


class TransportError(RuntimeError):
    pass


class RateLimited(TransportError):
    pass


_drive_lock=threading.Lock()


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


@contextlib.contextmanager
def delivery(path,drive):
    import drive_stage
    with _drive_lock:
        try:
            with drive_stage.stage(drive,path) as url:yield url
        except drive_stage.DriveError as exc:
            error=RateLimited if str(exc)=='Drive HTTP 429' else TransportError
            raise error(str(exc)) from None
        except (OSError,KeyError,ValueError):
            raise TransportError('Confira a autorização do Drive') from None


def prepare(token, ig, path, caption, drive, receipt):
    if not ig.isdigit() or graph(token,ig,fields='username').get('username')!=ACCOUNT:
        raise ValueError('Conta inesperada')
    if not path.is_file() or path.is_symlink() or path.suffix.lower()!='.mp4' or not caption.strip():
        raise ValueError('Confira o vídeo e a legenda')
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream,'sha256').hexdigest()
    with delivery(path,drive) as url:
        payload = dict(media_type='REELS',video_url=url,caption=caption,
                       trial_params={'graduation_strategy':'MANUAL'},share_to_feed=False)
        # Retry only preparation, never publication. Reuse the same live URL.
        for attempt in range(2):
            cid = graph(token,ig+'/media',payload)['id']
            if not cid.isdigit():raise ValueError('Contêiner inválido')
            job = dict(container=cid,account=ACCOUNT,sha256=digest,filename=path.name,
                       strategy='MANUAL',share_to_feed=False,caption=caption,ig=ig,published=False,created=time.time())
            job['source']='drive'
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
                   engine.HOME/'drive-tools',engine.HOME/f'trial-preview-{gid}.json')


if __name__=='__main__':
    import sys
    import engine
    result = prepare_game(engine,sys.argv[1])
    print(result['filename'],result['status'],'— sem publicação')
