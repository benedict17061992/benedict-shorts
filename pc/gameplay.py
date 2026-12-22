"""Score low-resolution samples without changing the source or the final encode."""
import array
import math
import random
import subprocess
import time
from PIL import Image, ImageChops, ImageStat

CLIP = 150
BLOCK = CLIP + 60
SIZE = (96, 54)
RATE = 4000


def samples(duration):
    # Scan short videos completely. Spread longer samples over the gameplay.
    if duration <= 450:
        return [(0, duration)]
    start = min(120, (duration-CLIP)*.25)
    end = duration-min(60, (duration-CLIP)*.15)
    width = (end-start)/2
    if width < BLOCK:
        return [(start,end-start)]
    return [(start+i*width+random.uniform(0,width-BLOCK),BLOCK) for i in range(2)]


def read(ff, path, start, length, args, deadline):
    timeout = min(80, deadline-time.monotonic())
    if timeout <= 0:
        raise TimeoutError
    return subprocess.check_output(
        [ff,'-nostdin','-v','error','-threads','2','-ss',str(start),'-i',str(path),
         '-t',str(length),*args,'pipe:1'], stderr=subprocess.DEVNULL, timeout=timeout,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))


def levels(raw):
    # Half-second RMS in dBFS. Variation rewards bursts over constant music.
    for i in range(0,len(raw)-RATE+1,RATE):
        values = array.array('h',raw[i:i+RATE])
        power = sum(v*v for v in values)/len(values)
        yield 10*math.log10(max(1,power)/32768**2)


def features(video, audio):
    size = SIZE[0]*SIZE[1]
    frames = len(video)//size
    db = list(levels(audio))
    last = None
    for i in range(frames):
        frame = Image.frombytes('L',SIZE,video[i*size:(i+1)*size])
        if last is not None:
            diff = ImageChops.difference(frame,last)
            motion = ImageStat.Stat(diff).mean[0]
            contrast = ImageStat.Stat(frame).stddev[0]
            blank = contrast < 7
            still = motion < 1.8 or blank
            # Avoid treating cuts, flashes and full-screen fades as action.
            action = 0 if still or motion > 55 else min(1,motion/14)
            sound = .5
            quiet = False
            if i < len(db):
                quiet = db[i] < -52
                sound = .6*min(1,max(0,(db[i]+45)/30)) + .4*min(1,abs(db[i]-db[i-1])/8)
            yield action,sound,still,blank,quiet
        last = frame


def longest(flags):
    run = best = 0
    for flag in flags:
        run = run+1 if flag else 0
        best = max(best,run)
    return best


def score(window):
    motion,sound,still,blank,quiet = zip(*window)
    n = len(window)
    freeze = longest(still)
    hook = sum(motion[:6])/6
    continuity = 1-(sum(still)+.5*sum(quiet))/n
    value = 40*sum(motion)/n + 25*sum(sound)/n + 20*continuity + 15*hook
    if any(blank[:6]):value -= 35
    value -= 2*max(0,freeze-2)+max(0,longest(quiet)-6)+3*sum(blank)
    # Prefer a clean segment even when a louder clip has a loading screen.
    clean = not any(blank[:6]) and longest(blank)<2 and freeze<6 and longest(quiet)<12
    return clean,value


def ranked(data, offset, duration, previous):
    span = duration-CLIP
    # One adjacent frame difference per pair of samples.
    count = 2*CLIP-1
    for i in range(len(data)-count+1):
        start = offset+i/2
        if start > span:break
        if previous is not None and abs(start-previous)<min(15,span/3):continue
        clean,value = score(data[i:i+count])
        yield clean,value,start


def choose(options):
    top = []
    for clean,value,start in sorted(options,reverse=True):
        if top and (clean!=top[0][0] or value<top[0][1]-10):break
        if all(abs(start-t[2])>=15 for t in top):
            top.append((clean,value,start))
            if len(top)==3:break
    return random.choice(top)[2] if top else None


def best_start(ff,path,duration,previous=None,audio_source=None):
    if duration<=CLIP:return 0
    deadline = time.monotonic()+180
    options = []
    blocks = samples(duration)
    # When every first-pass window contains a pause, explore unused gaps.
    extra = []
    if len(blocks)>1:
        cursor = 0
        for offset,length in blocks+[(duration,0)]:
            if offset-cursor>=BLOCK:
                extra.append((cursor+(offset-cursor-BLOCK)/2,BLOCK))
            cursor = offset+length
        random.shuffle(extra)
    for index,(start,length) in enumerate(blocks+extra[:4]):
        if index>=len(blocks) and any(item[0] for item in options):break
        try:
            video = read(ff,path,start,length,['-an','-vf','fps=2,scale=96:54,format=gray','-f','rawvideo'],deadline)
            try:
                audio = read(ff,audio_source or path,start,length,['-vn','-ac','1','-ar',str(RATE),'-f','s16le'],deadline)
            except (subprocess.SubprocessError,TimeoutError):
                audio = b''
            options.extend(ranked(list(features(video,audio)),start,duration,previous))
        except (subprocess.SubprocessError,TimeoutError):
            if time.monotonic()>=deadline:break
    return choose(options)


def select_clip(ff,probe,path,duration,previous=None,*,preview=False):
    # For heavy YouTube sources, analyze a small synchronized copy only.
    # Audio and final rendering always use the original file.
    from pathlib import Path
    import tempfile
    import re
    if (duration>CLIP and (preview or path.stat().st_size>1_000_000_000) and
            re.fullmatch(r'[a-zA-Z0-9_-]{11}',path.stem)):
        try:
            with tempfile.TemporaryDirectory(prefix='short-scan-') as root:
                cmd=['yt-dlp','--no-playlist','--no-progress','--retries','2','--fragment-retries','2',
                     '-f','bestvideo[height<=240]/bestvideo[height<=360]',
                     '-o',str(Path(root)/'scan.%(ext)s')]
                node=Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe'
                if node.exists():cmd+=['--js-runtimes','node:'+str(node)]
                import channel_download
                subprocess.run(channel_download.command(cmd)+['https://www.youtube.com/watch?v='+path.stem],
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=150,check=True,
                               creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                for proxy in Path(root).glob('scan.*'):
                    if abs(probe(proxy)-duration)<2:
                        result=best_start(ff,proxy,duration,previous,audio_source=path)
                        if result is not None:return result
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):pass
    return best_start(ff,path,duration,previous)
