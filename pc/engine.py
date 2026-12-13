# Benedict Shorts Engine - PC pilot. No Facebook files or credentials are accessed.
import os, sys, json, shutil, subprocess, random, threading, secrets, time, urllib.request
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from tkinter import Tk, filedialog

HOME=Path(os.environ.get("LOCALAPPDATA",str(Path.home()))) / "BenedictShortsEngine"
HOME.mkdir(parents=True,exist_ok=True)
CACHE=HOME/"originals"; CACHE.mkdir(exist_ok=True)
CONF=HOME/"config.json"; STATE=HOME/"state.json"
GAMES=[
 dict(id="ps2-airblade",name="AirBlade",platform="PlayStation 2",year="2002",publisher="Namco Hometek",developer="Criterion Games",tag="PS2",author="Spazbo4",url="https://archive.org/download/PS2_Longplay_Airblade/PS2_Longplay_Airblade.mp4",cover=""),
 dict(id="snes-cool-world",name="Cool World",platform="Super Nintendo",year="1992",publisher="Ocean Software",developer="Painting by Numbers",tag="SNES",author="MadMatty",url="https://archive.org/download/snes-longplay-cool-world-us/SNES_Longplay_-_Cool_World_-_US.mp4",cover="https://raw.githubusercontent.com/libretro-thumbnails/Nintendo_-_Super_Nintendo_Entertainment_System/master/Named_Boxarts/Cool%20World%20(USA).png")
]
def read(p,default):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default
def write(p,value):
    tmp=p.with_suffix(".tmp")
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(p)
config=read(CONF,{})
if not Path(config.get("output","/missing-folder")).is_dir():
    root=Tk();root.withdraw();root.attributes("-topmost",True)
    dest=filedialog.askdirectory(title="Selecione a pasta Benedict Shorts sincronizada com Google Drive",mustexist=True,initialdir=str(Path.home()/"Desktop"))
    root.destroy()
    if not dest:sys.exit("Pasta nao selecionada.")
    config["output"]=dest;write(CONF,config)
OUT=Path(config["output"])
FF=shutil.which("ffmpeg");PROBE=shutil.which("ffprobe")
if not FF or not PROBE:sys.exit("FFmpeg ou FFprobe nao encontrado no PATH.")
state=read(STATE,{"games":{},"selected":GAMES[0]["id"]})
lock=threading.RLock()
status="Pronto.";busy=False;token=secrets.token_urlsafe(32)
def game(gid):
    return next(g for g in GAMES if g["id"]==gid)
def log(text):
    global status
    with lock:status=text
    print(text,flush=True)
def probe(p):
    data=subprocess.check_output([PROBE,"-v","error","-show_format","-show_streams","-of","json",str(p)],text=True,encoding="utf-8")
    d=json.loads(data)
    if not any(s["codec_type"]=="video" for s in d["streams"]):raise RuntimeError("Arquivo sem video.")
    return float(d["format"]["duration"])
def source(g):
    p=CACHE/(g["id"]+".mp4")
    if p.exists():
        try:probe(p);return p
        except Exception:p.unlink()
    part=p.with_suffix(".part")
    log("Baixando "+g["name"]+"...")
    req=urllib.request.Request(g["url"],headers={"User-Agent":"BenedictShortsEngine/0.1"})
    with urllib.request.urlopen(req,timeout=60) as r,part.open("wb") as f:
        total=int(r.headers.get("Content-Length") or 0);n=0;last=0
        while True:
            chunk=r.read(1024*1024)
            if not chunk:break
            f.write(chunk);n+=len(chunk)
            if time.monotonic()-last>2:
                log(f"Download: {n/1048576:.0f} MB"+(f" / {total/1048576:.0f} MB" if total else ""));last=time.monotonic()
        if total and n!=total:raise RuntimeError("Download incompleto.")
    probe(part);part.replace(p);return p
def caption(g):
    return g["name"]+" - "+g["platform"]+" - "+g["year"]+"\n\n#"+g["tag"]+" #Gameplay\n\nCredits: World of Longplays / "+g["author"]+"\nhttps://longplays.org/"
def render(g,alternate):
    global busy
    try:
        src=source(g);duration=probe(src)
        if duration<65:raise RuntimeError("Gameplay menor que 65 segundos.")
        info=state["games"].get(g["id"],{})
        lo=min(duration-65,duration*.20);hi=max(lo,min(duration-65,duration*.80))
        start=random.uniform(lo,hi)
        if alternate and hi-lo>30:
            previous=info.get("start",-100)
            for _ in range(20):
                if abs(start-previous)>15:break
                start=random.uniform(lo,hi)
        # FFmpeg reads literal text from separate files, avoiding escaping titles.
        work=HOME/"render";work.mkdir(exist_ok=True)
        fonts=Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts"
        shutil.copyfile(fonts/"arialbd.ttf",work/"bold.ttf")
        shutil.copyfile(fonts/"arial.ttf",work/"regular.ttf")
        fields=[g["name"].upper(),"Release: "+g["year"],"Publisher: "+g["publisher"],"Developer: "+g["developer"],"Platform: "+g["platform"],"World of Longplays / "+g["author"]]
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
            proc=subprocess.Popen(cmd,cwd=work,stdout=subprocess.PIPE,stderr=errors,text=True)
            for line in proc.stdout:
                if line.startswith("out_time_us="):
                    try:log(f"Renderizando: {min(99,int(int(line.split('=')[1])/650000))}%")
                    except ValueError:pass
            if proc.wait()!=0:raise RuntimeError("FFmpeg falhou. Consulte ffmpeg.log na pasta do Engine.")
        if probe(tmp)<64:raise RuntimeError("Renderizacao incompleta.")
        name=g["id"]+"-"+str(int(time.time()))+".mp4"
        # Completed file only: sync a temporary file then rename on same volume.
        pending=OUT/(name+".part")
        shutil.copyfile(tmp,pending);pending.replace(OUT/name)
        (OUT/(Path(name).stem+".txt")).write_text(caption(g),encoding="utf-8")
        tmp.unlink(missing_ok=True)
        with lock:
            old=state["games"].get(g["id"],{})
            state["games"][g["id"]]={"state":"published" if old.get("state")=="published" else "generated","file":name,"start":start}
            write(STATE,state)
        log("Short pronto! Google Drive esta sincronizando.")
    except Exception as e:log("Erro: "+str(e))
    finally:
        with lock:busy=False
PAGE="""<!doctype html><html lang=pt-BR><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Benedict Shorts</title><style>body{background:#111315;color:#f4f4f4;font:16px system-ui;max-width:520px;margin:24px auto;padding:12px}button,select{background:#292d33;color:white;border:1px solid #484d55;border-radius:10px;padding:14px;margin:5px 0;width:100%;font:inherit}button.main{background:#eee;color:#111;font-weight:bold}button:disabled{opacity:.4}pre{white-space:pre-wrap;background:#191c20;padding:12px;border-radius:8px}small{color:#aaa}h2{margin-top:8px}</style><h2>BENEDICT SHORTS</h2><small>Engine PC · teste piloto</small><select id="games"></select><button class=main onclick="send('generate')">Gerar Shorts</button><button onclick="send('alternate')">Trocar trecho</button><p id="status"></p><pre id="caption"></pre><button onclick="copyText()">Copiar texto</button><button onclick="send('published')">Marcar como publicado</button><button onclick="send('pending')">Voltar a pendente</button><button onclick="if(confirm('Excluir somente o ultimo Short?'))send('delete_short')">Excluir Short</button><button onclick="if(confirm('Excluir original do cache?'))send('delete_original')">Excluir original</button><a href="https://drive.google.com/drive/computers" target="_blank" rel="noopener" style="color:#c6e2ff">Abrir Google Drive</a><script>const token='__TOKEN__';const sel=document.getElementById('games');let data;async function refresh(){try{const r=await fetch('/state',{cache:'no-store'});data=await r.json();const previous=sel.value;sel.replaceChildren();const randomOption=new Option('Sortear jogo pendente','random');sel.add(randomOption);for(const g of data.games){sel.add(new Option(g.name+' · '+g.platform+' · '+(g.state||'pendente'),g.id));}sel.value=previous||'random';if(!sel.value)sel.value='random';const g=data.games.find(x=>x.id===(sel.value==='random'?data.selected:sel.value));document.getElementById('caption').textContent=g?g.caption:'';document.getElementById('status').textContent=data.status;for(const b of document.querySelectorAll('button'))b.disabled=data.busy;}catch(e){document.getElementById('status').textContent='PC desconectado';}}async function send(action){try{let r=await fetch('/command',{method:'POST',headers:{'Content-Type':'application/json','X-Command-Token':token},body:JSON.stringify({action,id:sel.value})});let j=await r.json();if(!r.ok)alert(j.error);await refresh();}catch(e){alert('PC desconectado');}}async function copyText(){let t=document.getElementById('caption').textContent;try{await navigator.clipboard.writeText(t);}catch(e){prompt('Copie o texto',t);}}sel.onchange=refresh;refresh();setInterval(refresh,2000);</script></html>"""
class Handler(BaseHTTPRequestHandler):
    def response(self,status,body,typ="application/json; charset=utf-8"):
        raw=body.encode("utf-8");self.send_response(status);self.send_header("Content-Type",typ);self.send_header("Content-Length",str(len(raw)));self.send_header("Cache-Control","no-store");self.send_header("X-Frame-Options","DENY");self.send_header("X-Content-Type-Options","nosniff");self.end_headers();self.wfile.write(raw)
    def trusted_host(self):
        return self.headers.get('Host','').lower() in ('127.0.0.1:8765','localhost:8765')
    def do_GET(self):
        if not self.trusted_host():self.response(403,'{"error":"Host nao autorizado"}');return
        path=urlparse(self.path).path
        if path=="/":self.response(200,PAGE.replace("__TOKEN__",token),"text/html; charset=utf-8")
        elif path=="/state":
            with lock:
                self.response(200,json.dumps({"status":status,"busy":busy,"selected":state["selected"],"games":[{"id":g["id"],"name":g["name"],"platform":g["platform"],"caption":caption(g),"state":state["games"].get(g["id"],{}).get("state","")} for g in GAMES]},ensure_ascii=False))
        else:self.response(404,'{"error":"Not found"}')
    def do_POST(self):
        global busy,status
        if not self.trusted_host() or self.path!="/command" or not secrets.compare_digest(self.headers.get("X-Command-Token",""),token):
            self.response(403,'{"error":"Comando nao autorizado"}');return
        try:
            size=int(self.headers.get("Content-Length","0"))
            if not 0<size<4096:raise ValueError("Comando invalido.")
            data=json.loads(self.rfile.read(size))
            with lock:
                if busy:raise ValueError("Processamento em andamento.")
                action=data["action"];gid=data.get("id")
                if gid=="random":
                    if action=="generate":
                        pool=[g for g in GAMES if not state["games"].get(g["id"],{}).get("state")]
                        if not pool:raise ValueError("Nenhum jogo pendente no piloto.")
                        gid=random.choice(pool)["id"]
                    else:gid=state["selected"]
                g=game(gid)
                info=state["games"].setdefault(gid,{})
                if action in ("generate","alternate"):
                    if action=="alternate" and not (CACHE/(gid+".mp4")).exists():raise ValueError("Gere o primeiro Short antes.")
                    state["selected"]=gid;write(STATE,state);busy=True;status="Iniciando..."
                    threading.Thread(target=render,args=(g,action=="alternate"),daemon=True).start()
                elif action in ("published","pending"):
                    state["selected"]=gid;info["state"]="published" if action=="published" else "";write(STATE,state)
                elif action=="delete_original":
                    (CACHE/(gid+".mp4")).unlink(missing_ok=True);status="Original excluido."
                elif action=="delete_short":
                    name=info.get("file","")
                    if name and Path(name).name==name and name.startswith(gid+"-") and name.endswith(".mp4"):
                        (OUT/name).unlink(missing_ok=True);(OUT/(Path(name).stem+".txt")).unlink(missing_ok=True)
                    info.pop("file",None);write(STATE,state);status="Short excluido. Checklist preservada."
                else:raise ValueError("Comando desconhecido.")
            self.response(200,'{"ok":true}')
        except Exception as e:self.response(400,json.dumps({"error":str(e)}))
    def log_message(self,*args):pass
if __name__=="__main__":
    print("Benedict Shorts Engine - piloto local",flush=True)
    print("Pasta sincronizada:",OUT,flush=True)
    server=ThreadingHTTPServer(("127.0.0.1",8765),Handler)
    import webbrowser
    webbrowser.open("http://127.0.0.1:8765/")
    print("Painel: http://127.0.0.1:8765/ . Mantenha esta janela aberta.",flush=True)
    server.serve_forever()
