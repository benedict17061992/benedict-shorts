"""Private Drive staging. Only the temporary copy receives reader access."""
import contextlib
import hashlib
import json
import re
import secrets
import time

import requests

API='https://www.googleapis.com/drive/v3/files'
UPLOAD='https://www.googleapis.com/upload/drive/v3/files'
SCOPE='https://www.googleapis.com/auth/drive.file'


class DriveError(RuntimeError):
    pass


def call(method,url,**kwargs):
    try:
        r=requests.request(method,url,timeout=(15,180),allow_redirects=False,**kwargs)
        if 200<=r.status_code<300:return r.json() if r.content else {}
        raise DriveError('Drive HTTP '+str(r.status_code))
    except (requests.RequestException,ValueError):
        raise DriveError('Drive indisponível') from None


def auth(root):
    cfg=json.loads((root/'client.json').read_text('utf8'))['installed']
    refresh=(root/'refresh').read_text('utf8').strip()
    result=call('POST','https://oauth2.googleapis.com/token',data=dict(
        client_id=cfg['client_id'],client_secret=cfg['client_secret'],
        refresh_token=refresh,grant_type='refresh_token'))
    if result.get('scope',SCOPE)!=SCOPE:raise DriveError('Confira o acesso do Drive')
    return {'Authorization':'Bearer '+result['access_token']}


def cleanup(root,headers):
    for marker in root.glob('pending-*.id'):
        fid=marker.read_text('ascii')
        if not re.fullmatch(r'[\w-]+',fid):raise DriveError('ID inválido')
        url=API+'/'+fid
        try:
            meta=call('GET',url,headers=headers,params={'fields':'appProperties'})
            if meta.get('appProperties',{}).get('shortTrial')!=marker.stem:
                raise DriveError('Cópia não identificada')
            call('DELETE',url,headers=headers)
        except DriveError as exc:
            if str(exc)!='Drive HTTP 404':raise
        marker.unlink(missing_ok=True)


@contextlib.contextmanager
def stage(root,path):
    headers=auth(root)
    cleanup(root,headers)
    marker=root/('pending-'+secrets.token_hex(16)+'.id')
    obj=call('POST',API,headers=headers,json={'name':marker.stem+'.mp4',
        'mimeType':'video/mp4','appProperties':{'shortTrial':marker.stem}})
    fid=obj['id']
    if not re.fullmatch(r'[\w-]+',fid):raise DriveError('ID inválido')
    marker.write_text(fid,'ascii')
    try:
        with path.open('rb') as f:
            digest=hashlib.file_digest(f,'sha256').hexdigest()
            f.seek(0)
            info=call('PATCH',UPLOAD+'/'+fid,headers={**headers,'Content-Type':'video/mp4'},
                params={'uploadType':'media','fields':'sha256Checksum'},data=f)
        if info.get('sha256Checksum')!=digest:raise DriveError('Cópia divergente')
        call('POST',API+'/'+fid+'/permissions',headers=headers,
             json={'type':'anyone','role':'reader','allowFileDiscovery':False})
        yield 'https://drive.usercontent.google.com/download?id='+fid+'&export=download&confirm=t'
    finally:
        for delay in (0,3,10):
            time.sleep(delay)
            try:
                cleanup(root,headers)
                break
            except (DriveError,OSError):
                if delay==10:raise DriveError('Drive: verificar remoção da cópia temporária')
