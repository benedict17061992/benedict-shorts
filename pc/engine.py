from gameplay import CLIP
import channel_download
import releases, maintenance, autotrial, trailers, gallery, gzip, catalog, re, hmac, audit
import os, sys, json, shutil, subprocess, random, threading, secrets, time, urllib.request
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer



HOME=Path(os.environ.get("LOCALAPPDATA",str(Path.home()))) / "BenedictShortsEngine"
HOME.mkdir(parents=True,exist_ok=True)
CACHE=HOME/"originals"; CACHE.mkdir(exist_ok=True)
CONF=HOME/"config.json"; STATE=HOME/"shorts.json"
CAT=HOME/'catalog.json'
if not CAT.exists():catalog.refresh(CAT)
GAMES=json.loads(CAT.read_text(encoding='utf8'))
def read(p,default):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default
revision=secrets.token_hex(8)

def write(p,value):
    global revision
    tmp=p.with_suffix(".tmp")
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding="utf-8")
    if p==STATE and p.exists():
        backup=p.with_suffix('.backup.json')
        copy=backup.with_suffix('.tmp')
        shutil.copyfile(p,copy)
        copy.replace(backup)
    tmp.replace(p)
    revision=secrets.token_hex(8)
WIKI=read(HOME/'wikipedia.json',[])
GAMES=catalog.merge(releases.library(GAMES,read(HOME/'ps-releases.json',{})),WIKI)
AUDITOR=audit.Auditor(HOME)
AUDITOR.build(GAMES,WIKI,save_report=__name__=='__main__')
config=read(CONF,{})
OUT=Path(config["output"])
FF=shutil.which("ffmpeg");PROBE=shutil.which("ffprobe")
if not FF or not PROBE:sys.exit("FFmpeg ou FFprobe nao encontrado no PATH.")
try:
    state=read(STATE,{"games":{}})
except json.JSONDecodeError:
    state=read(STATE.with_suffix('.backup.json'),None)
    if not state:raise
    STATE.rename(HOME/f'checklist-danificado-{time.time_ns()}.json')
    write(STATE,state)
if state.get("selected") not in {g["id"] for g in GAMES}:
    state["selected"]=next((g["id"] for g in GAMES if g["id"] in state["games"]),GAMES[0]["id"])
lock=threading.RLock()
status="Pronto.";busy=False;token=secrets.token_urlsafe(32)
def with_trailer(g):
    item=state.get('trailers',{}).get(g['id'])
    if item and not g['videos']:
        return dict(g,videos=[item['video']],credit=item['channel'])
    return g

def game(gid):
    return with_trailer(next(g for g in GAMES if g['id']==gid))

def log(text):
    global status
    with lock:status=text
    if sys.stdout:print(text,flush=True)
def probe(p):
    data=subprocess.check_output([PROBE,"-v","error","-show_format","-show_streams","-of","json",str(p)],creationflags=subprocess.CREATE_NO_WINDOW,text=True,encoding="utf-8")
    d=json.loads(data)
    if not any(s["codec_type"]=="video" for s in d["streams"]):raise RuntimeError("Arquivo sem video.")
    return float(d["format"]["duration"])
def originals(g):
    return [CACHE/f"{v}.{ext}" for v in g["videos"] for ext in ("mkv","mp4","webm","mov") if (CACHE/f"{v}.{ext}").is_file()]

def selected_original(g):
    paths=originals(g)
    video=state['games'].get(g['id'],{}).get('video')
    if video:return next((p for p in paths if p.stem==video),None)
    return paths[0] if len(paths)==1 else None

def source(g,alternate):
    info=state['games'].get(g['id'],{})
    building=automation.data.get('building',{}) if automation else {}
    stock=building.get('gid')==g['id']
    retry=building.get('retry_video') if stock else None
    v=retry or (info.get('video') if alternate else None)
    if v not in g['videos']:v=random.choice([p.stem for p in originals(g)] or g['videos'])
    for path in originals(g):
        if path.stem==v:
            probe(path)
            return path
    if automation and automation.download_wait():
        raise ValueError(automation.download_wait())
    log("Baixando "+g['name'])
    node=Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe'
    cmd=['yt-dlp','--no-playlist','--continue','--retries','2','--fragment-retries','2','-f','bestvideo+bestaudio/best','--merge-output-format','mkv','--no-progress','-o',str(CACHE/(v+'.%(ext)s'))]
    if node.exists():cmd+=['--js-runtimes','node:'+str(node)]
    last_download=HOME/'download.log'
    for attempt in range(2):
        if last_download.exists():last_download.replace(HOME/'download.previous.log')
        try:
            with last_download.open('w') as f:
                subprocess.run(channel_download.command(cmd)+['https://www.youtube.com/watch?v='+v],stdout=f,stderr=f,check=True,timeout=2100,creationflags=subprocess.CREATE_NO_WINDOW)
            break
        except (subprocess.CalledProcessError,subprocess.TimeoutExpired) as exc:
            reason='Tempo de download esgotado' if isinstance(exc,subprocess.TimeoutExpired) else channel_download.reason(last_download)
            if attempt==0 and not retry and not isinstance(exc,subprocess.TimeoutExpired) and (
                    (stock and reason!=channel_download.LIMIT) or
                    (reason==channel_download.LOGIN and not (automation and automation.data.get('download_errors')))):
                log('Repetindo o download do mesmo gameplay.')
                continue
            if automation:
                automation.download_failed(reason,v,stock=stock)
                if automation.download_wait():raise ValueError(automation.download_wait()) from None
            raise ValueError('Falha no download do canal') from None
    if automation:automation.download_ok()
    return next(p for p in originals(g) if p.stem==v)

def caption(g):
    platform = {'PS1':'PlayStation', 'PS2':'PlayStation 2', 'PS3':'PlayStation 3',
                'PS4':'PlayStation 4', 'PS5':'PlayStation 5', 'PS5 Pro':'PlayStation 5 Pro',
                'Wii':'Nintendo Wii'}.get(g['platform'],g['platform'])
    title = ' | '.join(filter(None, (g['name'], platform+' Gameplay', g['year'])))
    if g.get('credit'):title+='\nCredit: '+g['credit']
    return f"{title}\n\n#{g['tag']} #Gameplay "

def short_name(g):
    def clean(text):
        text=re.sub(r'[<>:"/\\|?*\x00-\x1f]+',' ',text)
        return ' '.join(text.split()).strip(' .')
    title=clean(g['name'])
    if not title:raise ValueError('Confira o nome do jogo.')
    return f"{title[:140].rstrip(' .')} - {clean(g['platform'])}.mp4"

def output_path(filename):
    if not filename or Path(filename).name!=filename or ':' in filename or not filename.endswith('.mp4'):
        raise ValueError('Nome do Short inválido.')
    path=OUT/filename
    if path.is_symlink():raise ValueError('Atalho inesperado na pasta de saída.')
    return path

def unique_name(g):
    base=short_name(g)
    reserved={v['file'].casefold() for v in state['games'].values() if v.get('file')}
    candidate=base
    number=2
    while candidate.casefold() in reserved or output_path(candidate).exists():
        candidate=f'{base[:-4]} ({number}).mp4'
        number+=1
    return candidate

def render(g,alternate,keep_start=False,worker=False):
    global busy
    try:
        log('Conferindo dados de '+g['name'])
        g=details(g,True)
        missing=[label for key,label in [('year','ano'),('publisher','distribuidora'),('developer','desenvolvedora'),('platform','plataforma')] if not g.get(key,'').strip()]
        if missing:raise ValueError('Dados pendentes — '+', '.join(missing)+'. Veja a auditoria.')
        from layout import background, verify_opening
        work=HOME/"render";work.mkdir(exist_ok=True)
        cover=work/(g["id"]+".png")
        if g["cover"] and not cover.exists():
            try:
                with urllib.request.urlopen(g["cover"],timeout=15) as r:cover.write_bytes(r.read())
            except OSError:pass
        if not cover.exists():
            import covers
            log('Buscando capa de '+g['name'])
            cover=covers.resolve(g)
        if worker:
            if not cover:raise ValueError('Capa não encontrada')
            from PIL import Image
            with Image.open(cover) as image:image.verify()
        src=source(g,alternate or keep_start);duration=probe(src)
        info=state["games"].get(g["id"],{})
        span=max(0,duration-CLIP)
        previous=info.get('start',0) if alternate else None
        if alternate and not span:raise ValueError("O vídeo inteiro já foi usado.")
        if keep_start:
            start=info["start"]
        elif g.get('credit'):
            log('Analisando movimento e cortes do trailer')
            start=trailers.best_start(FF,src,duration,previous)
        else:
            import gameplay
            log('Escolhendo trecho por movimento, áudio e continuidade')
            start=gameplay.select_clip(FF,probe,src,duration,previous)
            if start is None:
                # A decoder timeout must not stop the queue.
                log('Análise indisponível · usando seleção de reserva')
                start=random.uniform(min(span*.25,120),span-min(span*.15,60))
                if alternate and abs(start-previous)<min(15,span/3):
                    start=span if previous<span/2 else 0
        background(g,cover,work/"bg.ppm")
        filters=["[0:v]scale=1080:608:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1,pad=1080:608:(ow-iw)/2:(oh-ih)/2:black,fps=fps=60:start_time=0[game]","[1:v]format=yuv420p[bg]","[bg][game]overlay=0:492:shortest=1[v]"]
        tmp=work/"output.mp4"
        cmd=[FF,"-y","-hide_banner","-loglevel","error","-ss",str(start),"-i",str(src),"-loop","1","-framerate","60","-i","bg.ppm"]
        cmd+=["-filter_complex",";".join(filters),"-map","[v]","-map","0:a:0?","-t",str(CLIP),"-c:v","libx264","-preset","veryfast","-crf","19","-pix_fmt","yuv420p","-c:a","aac","-b:a","192k","-movflags","+faststart","-progress","pipe:1","-nostats",str(tmp)]
        log("Renderizando em 1080x1920 / 60 FPS...")
        with (HOME/"ffmpeg.log").open("w",encoding="utf-8") as errors:
            proc=subprocess.Popen(cmd,cwd=work,stdout=subprocess.PIPE,stderr=errors,text=True,creationflags=subprocess.CREATE_NO_WINDOW)
            total_us=max(1,min(CLIP,duration)*1_000_000)
            with proc.stdout:
                for line in proc.stdout:
                    if line.startswith("out_time_us="):
                        try:
                            elapsed=int(line.split('=')[1])
                            log(f"Renderizando: {min(99,int(elapsed*100/total_us))}%")
                        except ValueError:pass
            if proc.wait()!=0:raise RuntimeError("FFmpeg falhou. Consulte ffmpeg.log na pasta do Engine.")
        if abs(probe(tmp)-min(duration,CLIP))>0.3:raise RuntimeError("Renderizacao incompleta.")
        verify_opening(FF,tmp)
        name=info.get('file') if alternate or keep_start else None
        with lock:
            if not OUT.is_dir():raise ValueError("Pasta de saída indisponível")
            if name:
                tmp.replace(output_path(name))
            else:
                name=unique_name(g)
                tmp.rename(output_path(name))
            state["games"][g["id"]]={"file":name,"start":start,"video":src.stem,"clip_seconds":CLIP,"source_file":src.name,"state":"generated"}
            write(STATE,state)
        freed=maintenance.discard_download(sys.modules[__name__],g['id']) if automation else 0
        if freed:
            with lock:
                automation.data['freed']=automation.data.get('freed',0)+freed
                try:automation.save()
                except OSError:pass
        log("Short pronto • "+g["name"]+(" • capa indisponível" if not cover else ""))
        return True
    except Exception as e:log("Erro: "+str(e))
    finally:
        if not worker:
            with lock:busy=False

def details(g,refresh=False):
    edits=state.get('metadata',{}).get(g['id'],{})
    g=AUDITOR.apply(dict(g,name=edits.get('name',g['name'])),refresh)
    if 'audit' in g:
        g['audit']={f:'manual' if edits.get(f) else v for f,v in g['audit'].items()}
        g['sources']=AUDITOR.reports[g['id']]['sources']
    if 'TpIGQbdUV-E' in g['videos']:
        g=dict(g,cover='https://raw.githubusercontent.com/libretro-thumbnails/Sony_-_PlayStation/master/Named_Boxarts/Twisted%20Metal%20(USA).png')
    return {**g,**{k:v for k,v in edits.items() if v}}

def pair(g):
    if g.get('variant'):return g['platform'],'yt:'+g['videos'][0]
    return g['platform'],catalog.identity(state.get('metadata',{}).get(g['id'],{}).get('name',g['name']))

def published():
    return {(v['platform'],v['identity']) for v in state['games'].values()
            if v.get('state')=='published' and 'identity' in v} | {
            pair(g) for g in GAMES if state['games'].get(g['id'],{}).get('state')=='published'}

def finish(g,info,data):
    key=g['id']
    filename=info.get('file')
    video=info.get('video')
    if data.get('revision')!=revision or data.get('file')!=filename:
        raise ValueError('Atualize o painel e confira o Short selecionado.')
    if not filename or not video or video not in g['videos']:
        raise ValueError('Não foi possível confirmar os arquivos deste Short.')
    if not OUT.is_dir() or not CACHE.is_dir():
        raise ValueError('Pasta indisponível. Tente novamente.')
    if any(k!=key and v.get('file') and v.get('video')==video
           for k,v in state['games'].items()):
        raise ValueError('Este original também é usado em outro Short. Use a opção de manter os arquivos.')
    paths=[p for p in originals(g) if p.stem==video]
    if info.get('source_file'):
        paths=[p for p in paths if p.name==info['source_file']]
    if len(paths)>1:
        raise ValueError('Há mais de um original possível. Arquivos preservados.')
    targets=[output_path(filename),*paths]
    if any(p.is_symlink() or (p.exists() and not p.is_file()) for p in targets):
        raise ValueError('Arquivo inesperado. Exclusão cancelada.')
    # Commit the checklist before removing any media. A failed cleanup can be retried.
    record=dict(info,state='published',platform=g['platform'],identity=pair(g)[1],cleanup=True)
    state['games'][key]=record
    try:
        write(STATE,state)
    except Exception:
        state['games'][key]=info
        raise
    try:
        for path in targets:path.unlink(missing_ok=True)
    except OSError:
        log('Concluído • exclusão pendente. Feche o vídeo e toque em Tentar exclusão novamente.')
        return
    record.pop('file')
    record['removed']=True
    record.pop('cleanup')
    write(STATE,state)
    log('Concluído • '+details(g)['name']+' • original e Short removidos da pasta local e sincronizada.')

automation=autotrial.Queue(sys.modules[__name__]) if __name__=='__main__' else None

def run(action,data):
    global busy
    if busy or (automation and (automation.data.get('building') or automation.data.get('extra')) and action in ('random','generate','alternate')):raise ValueError('Aguarde o processamento.')
    used=published() if action in ('generate','alternate','random') else set()
    if action=='random':
        # Older channel matches only affect random draws, never project progress.
        used.update(pair(g) for g in GAMES if g['id'] in state.get('prior_channel_matches',{}))
        used.update(pair(g) for g in GAMES if state['games'].get(g['id'],{}).get('file'))
        pool=[g for g in GAMES if g['videos'] and not g.get('priority') and pair(g) not in used]
        if not pool:
            approved=state.get('trailers',{})
            pool=[with_trailer(g) for g in GAMES if not g['videos']
                  and approved.get(g['id'],{}).get('confirmed_at') and pair(g) not in used]
        if not pool:
            raise ValueError('Sem jogos disponíveis no canal ou trailers autorizados. Em Listas, escolha um jogo sem gameplay e toque em Buscar trailers oficiais.')
        g=random.choice(pool)
    else:g=game(data['id'])
    k=g['id']
    if automation and automation.reserved(k):
        raise ValueError('Jogo reservado para o próximo Trial.')
    info=state['games'].setdefault(k,{})
    if action=='authorizeTrailer':
        if g['videos'] or info.get('file') or data.get('confirmed') is not True:
            raise ValueError('Seleção indisponível.')
        file=HOME/'trailers'/(k+'.json')
        cache=read(file,{})
        if cache.get('name')!=details(g)['name'] or cache.get('platform')!=g['platform']:
            raise ValueError('Refaça a busca para este jogo.')
        item=next((i for i in cache['items'] if i['video']==data['video']),None)
        if not item or not trailers.candidate(details(g),dict(item,id=item['video'])) or trailers.CHANNELS.get(item['channel_id'])!=item['channel']:
            raise ValueError('Canal não reconhecido.')
        state.setdefault('trailers',{})[k]=dict(item,confirmed_at=time.time())
        log('Trailer selecionado. Permissão informada pelo usuário.')
    elif action=='removeTrailer':
        if info.get('file') or originals(g):raise ValueError('Remova os arquivos antes de trocar a fonte.')
        state.get('trailers',{}).pop(k,None)
        log('Trailer desvinculado.')
    elif action in ('random','generate','alternate'):
        if not g['videos']:raise ValueError('Sem gameplay do canal nesta plataforma.')
        if pair(g) in used:raise ValueError('Jogo já publicado nesta plataforma.')
        if action=='alternate' and not info.get('file'):raise ValueError('Gere o Short primeiro.')
        if action=='generate' and info.get('file'):raise ValueError('Use Trocar trecho.')
        state['selected']=k
        write(STATE,state)
        busy=True
        log('Preparando '+details(g)['name'])
        threading.Thread(target=render,args=(g,action=='alternate'),daemon=True).start()
        return
    elif action=='finish':
        return finish(g,info,data)
    if action in ('authorizeTrailer','removeTrailer'):
        write(STATE,state)
        return
    if info.get('cleanup') and action!='undo':
        raise ValueError('Conclua a exclusão pendente ou desfaça a conclusão.')
    if action=='original':
        path=selected_original(g)
        if not path:raise ValueError('Nenhum original identificado para este Short.')
        path.unlink()
        log('Original local excluído.')
    elif action=='delete':
        if not info.get('file'):raise ValueError('Não há Short para excluir.')
        if not OUT.is_dir():raise ValueError('Pasta de saída indisponível.')
        output_path(info['file']).unlink(missing_ok=True)
        info.pop('file',None)
        info['removed']=True
        if info.get('state')!='published':info['state']=''
        log('Short excluído.')
    elif action=='publish':
        info.update(state='published',platform=g['platform'],identity=pair(g)[1])
        log('Concluído • '+details(g)['name'])
    elif action=='undo':
        ids={item['id'] for item in GAMES if pair(item)==pair(g)}
        for key,record in state['games'].items():
            if key in ids or (record.get('platform'),record.get('identity'))==pair(g):
                if record.pop('cleanup',False) and record.get('file') and not output_path(record['file']).exists():
                    record.pop('file',None)
                record['state']='generated' if record.get('file') else ''
        log('Marcação removida.')
    elif action=='edit':
        values={key:data[key].strip()[:120] for key in ('name','year','publisher','developer')}
        if not any(c.isalnum() for c in values['name']) or (values['year'] and not re.fullmatch('[0-9]{4}',values['year'])):raise ValueError('Confira nome e ano.')
        previous=details(g)
        edits=state.setdefault('metadata',{}).setdefault(k,{})
        if values['name']!=previous['name']:
            if g.get('credit'):raise ValueError('Desvincule o trailer antes de renomear.')
            edits.clear()
            edits['name']=values['name']
        for field in audit.FIELDS:
            if values[field]!=previous[field]:edits[field]=values[field]
        if info.get('state')=='published':info['identity']=pair(g)[1]
        log('Dados salvos. Usados na próxima renderização.')
    else:raise ValueError('Comando inválido.')
    write(STATE,state)

def snapshot(compact=False):
    used=published()
    rows=[]
    cached={p.stem for p in CACHE.iterdir() if p.suffix.lower() in ('.mkv','.mp4','.webm','.mov')}
    for item in GAMES:
        if compact and not item["videos"] and item["id"] not in state["games"] and item["id"]!=state["selected"]:
            continue
        g=details(with_trailer(item))
        info=state['games'].get(g['id'],{})
        video=info.get('video')
        original=video in cached if video else len(cached.intersection(g['videos']))==1
        rows.append(dict(instagram=info.get('instagram'),feed=info.get('feed'),file=info.get("file"),cleanup=bool(info.get("cleanup")),original=original,id=g['id'],name=g['name'],platform=g['platform'],year=g['year'],publisher=g['publisher'],developer=g['developer'],video=bool(g['videos']),credit=g.get('credit'),canSearch=not item['videos'] and g['platform'] in trailers.SYSTEMS,wiki=g.get('wiki',''),caption=caption(g),audit=g.get('audit'),sources=g.get('sources'),done=pair(g) in used,marked=pair(g) in used,ready=bool(info.get('file'))))
    return rows

KEY=HOME/'panel.key'
if not KEY.exists():KEY.write_text(secrets.token_urlsafe(32))
token=KEY.read_text().strip()
PAGE=Path(__file__).with_name('panel.html').read_text(encoding='utf8')
phone=gallery.Gallery(HOME)
class Handler(BaseHTTPRequestHandler):
    def sync_get(self):
        auth=self.headers.get('X-Sync-Key','')
        with lock:
            if self.path=='/sync/pair':
                key=phone.exchange(auth)
                return self.reply(dict(key=key) if key else {},200 if key else 403)
            if not phone.valid(auth):return self.reply({},403)
            if self.path=='/sync/list':
                phone.last_contact=int(time.time())
                return self.reply(gallery.manifest(state['games'],output_path))
            match=re.fullmatch(r'/sync/file/([a-z0-9]+)/([0-9a-f]{64})',self.path)
            if not match:return self.reply({},404)
            k,sha=match.groups()
            entry=gallery.item(k,state['games'].get(k,{}),output_path)
            if not entry or sha!=entry['sha']:return self.reply({},404)
            stream=output_path(entry['name']).open('rb')
        with stream:
            self.send_response(200)
            self.send_header('Cache-Control','no-store')
            self.send_header('Content-Type','video/mp4')
            self.send_header('Content-Length',str(entry['size']))
            self.end_headers()
            shutil.copyfileobj(stream,self.wfile,256*1024)

    def reply(self,obj,code=200,html=False):
        body=(obj if html else json.dumps(obj)).encode()
        self.send_response(code)
        self.send_header('Content-Type',('text/html' if html else 'application/json')+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        if len(body)>50000 and 'gzip' in self.headers.get('Accept-Encoding',''):
            body=gzip.compress(body,compresslevel=2)
            self.send_header('Content-Encoding','gzip')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        host=self.server.server_address[0]
        if self.headers.get('Host') not in (host+':8765',*(['localhost:8765'] if host=='127.0.0.1' else [])):return self.reply({},403)
        if self.path.startswith('/sync/'):return self.sync_get()
        if self.path=='/':return self.reply(PAGE.replace('LOCAL_KEY',token if host=='127.0.0.1' else ''),html=True)
        if not hmac.compare_digest(self.headers.get('X-Key',''),token):return self.reply({},403)
        with lock:
            result=dict(trials=automation.summary() if automation else {},paired=bool(phone.key),lastContact=phone.last_contact,revision=revision,status=status,busy=busy,selected=state['selected'])
            if self.path in ('/list','/channel'):result['games']=snapshot(self.path=='/channel')
        self.reply(result)

    def do_POST(self):
        if not hmac.compare_digest(self.headers.get('X-Key',''),token):return self.reply({},403)
        try:
            n=int(self.headers['Content-Length'])
            if not 0<n<=4096:raise ValueError('Pedido inválido.')
            data=json.loads(self.rfile.read(n))
            if self.path=='/trailers':
                with lock:
                    g=details(game(data['id']))
                    if g['videos']:raise ValueError('Este jogo já tem vídeo.')
                try:return self.reply(dict(items=trailers.search(HOME,g)))
                except (OSError,subprocess.SubprocessError):raise ValueError('Busca indisponível. Tente novamente.')
            with lock:
                if self.path=='/trials-pause' and automation:
                    if type(data.get('pause')) is not bool:raise ValueError('Opção inválida')
                    automation.toggle(data['pause'])
                    return self.reply(automation.summary())
                if self.path=='/gallery-code':
                    return self.reply({'code':phone.issue()})
                if self.path!='/command':return self.reply({},404)
                if data.get('revision',revision)!=revision:
                    return self.reply(dict(error='A lista mudou. Confira o jogo e tente novamente.'),409)
                run(data['action'],data)
                self.reply(dict(selected=state['selected']))
        except Exception as e:self.reply(dict(error=str(e)),400)
    def log_message(self,*args):pass

def reload_catalog(db=None):
    global revision,AUDITOR
    base=read(CAT,[])
    if db is None:db=read(HOME/'ps-releases.json',{})
    merged=catalog.merge(releases.library(base,db),WIKI)
    checked=audit.Auditor(HOME)
    checked.build(merged,WIKI)
    GAMES[:]=merged
    AUDITOR=checked
    revision=secrets.token_hex(8)

def update_catalog():
    if time.time()-CAT.stat().st_mtime<86400:return
    try:
        catalog.refresh(CAT)
        with lock:reload_catalog()
    except Exception as exc:
        (HOME/'refresh.log').write_text(str(exc),encoding='utf8')

def mobile():
    ts=Path(os.environ['ProgramFiles'])/'Tailscale/tailscale.exe'
    while True:
        try:
            ip=subprocess.check_output([ts,'ip','-4'],text=True,creationflags=subprocess.CREATE_NO_WINDOW,timeout=8).strip()
            if re.fullmatch(r'100\.\d+\.\d+\.\d+',ip):
                with ThreadingHTTPServer((ip,8765),Handler) as server:
                    (HOME/'Celular.url').write_text(f'[InternetShortcut]\nURL=http://{ip}:8765/#{token}\n')
                    server.serve_forever()
        except (OSError,subprocess.SubprocessError):pass
        time.sleep(30)

if __name__=='__main__':
    with ThreadingHTTPServer(('127.0.0.1',8765),Handler) as server:
        threading.Thread(target=releases.watch,args=(sys.modules[__name__],),daemon=True).start()
        threading.Thread(target=update_catalog,daemon=True).start()
        threading.Thread(target=mobile,daemon=True).start()
        threading.Thread(target=automation.loop,daemon=True).start()
        server.serve_forever()
