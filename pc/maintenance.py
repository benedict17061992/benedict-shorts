"""Clean engine temporaries and recycle verified published copies only."""
import hashlib
import re
import subprocess
import time

PART = re.compile(r'([A-Za-z0-9_-]{11})(?:\.f[\w-]+)?\.(?:webm|mp4|mkv|mov|m4a)(?:\.part(?:-Frag\d+)?|\.ytdl)')


def remove(path, folder, before):
    try:
        if (folder.is_symlink() or folder.resolve()!=folder.absolute()
                or path.is_symlink() or not path.is_file() or path.resolve().parent!=folder):
            return 0
        st=path.stat()
        if st.st_mtime>before or st.st_nlink!=1:return 0
        path.unlink()
        return st.st_size
    except OSError:
        return 0


def sweep(e,data,now=None):
    now=time.time() if now is None else now
    freed=0
    with e.lock:
        if e.busy or data.get('building'):return 0
        active=data.get('job',{}).get('gid')
        skipped=data.get('skipped',{})
        known=set()
        protected=set()
        failed=set()
        for g in e.GAMES:
            known.update(g['videos'])
            if g['id']==active:protected.update(g['videos'])
            if skipped.get(g['id'],0)>now:failed.update(g['videos'])
        # Incomplete fragments from interrupted merges, never a full source.
        fragments=re.compile(r'([A-Za-z0-9_-]{11})\.(?:f[0-9]+|temp)\.(?:mp4|webm|mkv|m4a)')
        for p in e.CACHE.iterdir():
            match=PART.fullmatch(p.name) or fragments.fullmatch(p.name)
            if match and match[1] in known and match[1] not in protected:
                age=600 if match[1] in failed else (21600 if p.name.endswith(".part") else 86400)
                freed+=remove(p,e.CACHE,now-age)
        render=e.HOME/'render'
        for name in ('bg.ppm','output.mp4'):
            freed+=remove(render/name,render,now-600)
        for gid in e.state['games']:
            freed+=discard_download(e,gid)
        recycle_published(e,data,now)
        return freed


def discard_download(e,gid):
    """Drop only the matched local copy after the final MP4 is durable and playable."""
    from autotrial import verify_media
    records=e.state['games']
    info=records.get(gid,{})
    source=info.get('source_file','')
    video=info.get('video','')
    if info.get('state') not in ('generated','published') or not info.get('file'):return 0
    if not re.fullmatch(r'[A-Za-z0-9_-]{11}',video):return 0
    if source not in [video+ext for ext in ('.mkv','.mp4','.webm','.mov')]:return 0
    if any(k!=gid and r.get('video')==video and r.get('file') for k,r in records.items()):return 0
    try:
        path=e.CACHE/source
        if not path.is_file() or video not in e.game(gid)['videos']:return 0
        final=e.output_path(info['file'])
        if not final.is_file() or final.is_symlink():return 0
        if final.samefile(path) or final.resolve().parent!=e.OUT.resolve():return 0
        if final.stat().st_mtime_ns<path.stat().st_mtime_ns:return 0
        verify_media(e,final)
        if abs(e.probe(final)-min(info.get('clip_seconds',65),e.probe(path)))>0.3:return 0
        return remove(path,e.CACHE,final.stat().st_mtime)
    except (OSError,ValueError,StopIteration,KeyError,RuntimeError,subprocess.SubprocessError):
        return 0


def recycle(path):
    from send2trash import send2trash
    if send2trash.__module__!='send2trash.win.modern':
        raise OSError('Lixeira do Windows indisponível')
    send2trash(str(path))


def recycle_published(e,data,now):
    protected=set(data.get('backup',{}))
    for job in [data.get('job',{}),data.get('building',{})]+data.get('later',[])+data.get('stock',[]):
        protected.add(job.get('gid'))
    for row in data.get('history',[]):
        gid=row.get('gid')
        record=e.state['games'].get(gid,{})
        name=record.get('file')
        confirmed=row.get('confirmed')
        if not name or gid in protected or record.get('cleanup'):continue
        if not confirmed or now-confirmed<86400 or not row.get('sha256'):continue
        if record.get('state')!='published' or not row.get('media') or record.get('instagram')!=row['media']:continue
        if any(k!=gid and str(v.get('file','')).casefold()==name.casefold() for k,v in e.state['games'].items()):continue
        try:
            path=e.output_path(name)
            if (path.suffix.lower()!='.mp4' or not path.is_file() or path.is_symlink()
                    or path.resolve().parent!=e.OUT.resolve() or path.stat().st_nlink!=1):continue
            with path.open('rb') as stream:
                if hashlib.file_digest(stream,'sha256').hexdigest()!=row['sha256']:continue
            recycle(path)
            if not path.exists():
                record.pop('file',None)
                record['recycled_at']=now
                e.write(e.STATE,e.state)
        except (ImportError,OSError,ValueError,RuntimeError):
            e.log('Lixeira indisponível · cópia preservada')
