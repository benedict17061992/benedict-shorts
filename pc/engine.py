import catalog, re, hmac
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
def write(p,value):
    tmp=p.with_suffix(".tmp")
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(p)
config=read(CONF,{})
OUT=Path(config["output"])
FF=shutil.which("ffmpeg");PROBE=shutil.which("ffprobe")
if not FF or not PROBE:sys.exit("FFmpeg ou FFprobe nao encontrado no PATH.")
state=read(STATE,{"games":{}})
if state.get("selected") not in {g["id"] for g in GAMES}:
    state["selected"]=next(iter(state["games"]),GAMES[0]["id"])
lock=threading.RLock()
status="Pronto.";busy=False;token=secrets.token_urlsafe(32)
def game(gid):
    return next(g for g in GAMES if g["id"]==gid)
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

def source(g,alternate):
    info=state['games'].get(g['id'],{})
    v=info.get('video') if alternate else None
    if v not in g['videos']:v=random.choice(g['videos'])
    for path in originals(g):
        if path.stem==v:return path
    log("Baixando "+g['name'])
    node=Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe'
    cmd=['yt-dlp','--no-playlist','--continue','--retries','10','--fragment-retries','10','-f','bestvideo+bestaudio/best','--merge-output-format','mkv','--no-progress','-o',str(CACHE/(v+'.%(ext)s'))]
    if node.exists():cmd+=['--js-runtimes','node:'+str(node)]
    with (HOME/'download.log').open('w') as f:
        subprocess.run(cmd+['https://www.youtube.com/watch?v='+v],stdout=f,stderr=f,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
    return next(p for p in originals(g) if p.stem==v)

def caption(g):
    return f"{g['name']} - {g['platform']} - {g['year'] or '[confirmar ano]'}\n\n#{g['tag']} #Gameplay #Shorts #BenedictPlays\n\nCréditos: BenedictPlays"

def render(g,alternate):
    global busy
    try:
        src=source(g,alternate);duration=probe(src)
        info=state["games"].get(g["id"],{})
        span=max(0,duration-65)
        start=random.uniform(0,span)
        if alternate:
            if not span:raise ValueError("O vídeo inteiro já foi usado.")
            previous=info.get('start',0)
            if abs(start-previous)<min(15,span/3):start=span if previous<span/2 else 0
        # FFmpeg reads literal text from separate files, avoiding escaping titles.
        work=HOME/"render";work.mkdir(exist_ok=True)
        fonts=Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts"
        shutil.copyfile(fonts/"arialbd.ttf",work/"bold.ttf")
        shutil.copyfile(fonts/"arial.ttf",work/"regular.ttf")
        fields=[g["name"].upper(),"Release: "+(g["year"] or "—"),"Publisher: "+(g["publisher"] or "—"),"Developer: "+(g["developer"] or "—"),"Platform: "+g["platform"],"BenedictPlays"]
        for i,value in enumerate(fields):(work/f"t{i}.txt").write_text(value,encoding="utf-8")
        # Gameplay is fitted, not stretched or cropped. Original sound only.
        filters=["[0:v]scale=1080:608:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1,pad=1080:608:(ow-iw)/2:(oh-ih)/2:black,fps=60[game]","[1:v]format=yuv420p[bg]","[bg][game]overlay=0:492:shortest=1[base]"]
        cover=work/"cover.png";has_cover=False
        if g["cover"]:
            try:
                if cover.exists():cover.unlink()
                with urllib.request.urlopen(g["cover"],timeout=15) as r:cover.write_bytes(r.read())
                has_cover=True
            except Exception:has_cover=False
        if has_cover:filters.extend(["[2:v]scale=324:458:force_original_aspect_ratio=decrease[cover]","[base][cover]overlay=60:1128[art]"]);base="[art]"
        else:base="[base]"
        textfilters=[]
        for i,value in enumerate(fields):
            if i==0:font="bold.ttf";size=min(118,int(1700/max(1,len(value))));x="(w-tw)/2";y="300-th/2"
            elif i==5:font="regular.ttf";size=27;x="(w-tw)/2";y="1610-th/2"
            else:font="regular.ttf";size=min(49,int(970/max(1,len(value))));x="410" if has_cover else "(w-tw)/2";y=f"{1155+(i-1)*110}-th/2"
            textfilters.append(f"drawtext=fontfile={font}:textfile=t{i}.txt:expansion=none:fontcolor=white:fontsize={size}:x={x}:y={y}")
        filters.append(base+",".join(textfilters)+",format=yuv420p[v]")
        # Generate a static gradient background as PPM, independent of image libraries.
        with (work/"bg.ppm").open("wb") as f:
            f.write(b"P6\n1080 1920\n255\n")
            for y in range(1920):
                a=y/1919;v=round(90*(1-a)+16*a);f.write(bytes((v,v,v))*1080)
        tmp=work/"output.mp4"
        cmd=[FF,"-y","-hide_banner","-loglevel","error","-ss",str(start),"-i",str(src),"-loop","1","-framerate","60","-i","bg.ppm"]
        if has_cover:cmd+=["-i","cover.png"]
        cmd+=["-filter_complex",";".join(filters),"-map","[v]","-map","0:a:0?","-t","65","-c:v","libx264","-preset","veryfast","-crf","19","-pix_fmt","yuv420p","-c:a","aac","-b:a","192k","-movflags","+faststart","-progress","pipe:1","-nostats",str(tmp)]
        log("Renderizando em 1080x1920 / 60 FPS...")
        with (HOME/"ffmpeg.log").open("w",encoding="utf-8") as errors:
            proc=subprocess.Popen(cmd,cwd=work,stdout=subprocess.PIPE,stderr=errors,text=True,creationflags=subprocess.CREATE_NO_WINDOW)
            for line in proc.stdout:
                if line.startswith("out_time_us="):
                    try:log(f"Renderizando: {min(99,int(int(line.split('=')[1])/650000))}%")
                    except ValueError:pass
            if proc.wait()!=0:raise RuntimeError("FFmpeg falhou. Consulte ffmpeg.log na pasta do Engine.")
        if probe(tmp)<min(duration,65)-0.3:raise RuntimeError("Renderizacao incompleta.")
        name=g["id"]+".mp4"
        with lock:
            if not OUT.is_dir():raise ValueError("Pasta de saída indisponível")
            tmp.replace(OUT/name)
            state["games"][g["id"]]={"file":name,"start":start,"video":src.stem,"state":"generated"}
            write(STATE,state)
        log("Short pronto • "+g["name"])
    except Exception as e:log("Erro: "+str(e))
    finally:
        with lock:busy=False

def details(g):
    if 'TpIGQbdUV-E' in g['videos']:
        g=dict(g,publisher='Sony Computer Entertainment',developer='SingleTrac',cover='https://raw.githubusercontent.com/libretro-thumbnails/Sony_-_PlayStation/master/Named_Boxarts/Twisted%20Metal%20(USA).png')
    return {**g,**state.get('metadata',{}).get(g['id'],{})}

def pair(g):
    return g['platform'],catalog.normalize(details(g)['name'])

def published():
    return {pair(g) for g in GAMES if state['games'].get(g['id'],{}).get('state')=='published'}

def run(action,data):
    global busy
    if busy:raise ValueError('Aguarde o processamento.')
    used=published()
    if action=='random':
        pool=[g for g in GAMES if pair(g) not in used and not state['games'].get(g['id'],{}).get('file')]
        if not pool:raise ValueError('Todos os jogos estão prontos ou publicados.')
        g=random.choice(pool)
    else:g=game(data['id'])
    k=g['id']
    info=state['games'].setdefault(k,{})
    if action in ('random','generate','alternate'):
        if pair(g) in used:raise ValueError('Jogo já publicado nesta plataforma.')
        if action=='alternate' and not info.get('file'):raise ValueError('Gere o Short primeiro.')
        if action=='generate' and info.get('file'):raise ValueError('Use Trocar trecho.')
        state['selected']=k
        write(STATE,state)
        busy=True
        log('Preparando '+details(g)['name'])
        threading.Thread(target=render,args=(details(g),action=='alternate'),daemon=True).start()
        return
    if action=='original':
        for path in originals(g):path.unlink()
        log('Original local excluído.')
    elif action=='delete':
        (OUT/(k+'.mp4')).unlink(missing_ok=True)
        info.pop('file',None)
        if info.get('state')!='published':info.clear()
        log('Short excluído.')
    elif action=='publish':info['state']='published'
    elif action=='undo':info['state']='generated' if info.get('file') else ''
    elif action=='edit':
        values={key:data[key].strip()[:120] for key in ('name','year','publisher','developer')}
        if not catalog.normalize(values['name']) or not re.fullmatch('[0-9]{4}',values['year']):raise ValueError('Confira nome e ano.')
        state.setdefault('metadata',{})[k]=values
        log('Dados salvos. Usados na próxima renderização.')
    else:raise ValueError('Comando inválido.')
    write(STATE,state)

def snapshot():
    used=published()
    rows=[]
    for item in GAMES:
        g=details(item)
        info=state['games'].get(g['id'],{})
        rows.append(dict(id=g['id'],name=g['name'],platform=g['platform'],year=g['year'],publisher=g['publisher'],developer=g['developer'],caption=caption(g),done=pair(g) in used,marked=info.get('state')=='published',ready=bool(info.get('file'))))
    return rows

KEY=HOME/'panel.key'
if not KEY.exists():KEY.write_text(secrets.token_urlsafe(32))
token=KEY.read_text().strip()
PAGE=Path(__file__).with_name('panel.html').read_text(encoding='utf8')
class Handler(BaseHTTPRequestHandler):
    def reply(self,obj,code=200,html=False):
        body=(obj if html else json.dumps(obj)).encode()
        self.send_response(code)
        self.send_header('Content-Type',('text/html' if html else 'application/json')+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        host=self.server.server_address[0]
        if self.headers.get('Host') not in (host+':8765',*(['localhost:8765'] if host=='127.0.0.1' else [])):return self.reply({},403)
        if self.path=='/':return self.reply(PAGE.replace('LOCAL_KEY',token if host=='127.0.0.1' else ''),html=True)
        if not hmac.compare_digest(self.headers.get('X-Key',''),token):return self.reply({},403)
        with lock:
            result=dict(status=status,busy=busy,selected=state['selected'])
            if self.path=='/list':result['games']=snapshot()
            self.reply(result)

    def do_POST(self):
        if not hmac.compare_digest(self.headers.get('X-Key',''),token):return self.reply({},403)
        try:
            n=int(self.headers['Content-Length'])
            if not 0<n<=4096:raise ValueError('Pedido inválido.')
            data=json.loads(self.rfile.read(n))
            with lock:
                run(data['action'],data)
                self.reply(dict(selected=state['selected']))
        except Exception as e:self.reply(dict(error=str(e)),400)
    def log_message(self,*args):pass

def update_catalog():
    if time.time()-CAT.stat().st_mtime<86400:return
    try:
        catalog.refresh(CAT)
        additions=json.loads(CAT.read_text(encoding='utf8'))
        with lock:
            known={g['id']:g for g in GAMES}
            known.update({g['id']:g for g in additions})
            GAMES[:]=sorted(known.values(),key=lambda g:(g['platform'],g['name']))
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
        threading.Thread(target=update_catalog,daemon=True).start()
        threading.Thread(target=mobile,daemon=True).start()
        server.serve_forever()
