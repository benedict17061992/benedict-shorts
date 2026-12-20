"""Search public metadata only. Video use requires a separate explicit confirmation."""
import json
import re
from gameplay import CLIP
import subprocess
import time
from pathlib import Path
from PIL import Image, ImageChops, ImageStat
from audit import key, save

CHANNELS={
 'UC-2Y8dQb0S6DtpxNgAKoJKA':'PlayStation',
 'UCjBp_7RuDBUYbd1LegWEJ8g':'Xbox',
 'UCGIY_O-8vW4rfX98KlMkvRg':'Nintendo',
 'UC0KU8F9jJqSLS11LRXvFWmg':'Ubisoft',
 'UCW7h-1mymnJ96akzjrmiIgA':'Capcom USA',
 'UCVkqs_Q88BDmyaWwjYJ8_Ig':'SEGA',
 'UC_ntXHv-XdKCD7CPynVvnQw':'Bandai Namco Entertainment America',
 'UC6VcWc1rAoWdBCM0JxrRQ3A':'Rockstar Games',
}
SYSTEMS={'PS3':'PlayStation','PS5':'PlayStation','Xbox 360':'Xbox','Wii':'Nintendo',
         'Nintendo Switch':'Nintendo','Nintendo Switch 2':'Nintendo','PC':''}

def candidate(g,row):
    title=row.get('title') or ''
    channel=CHANNELS.get(row.get('channel_id'))
    if not channel or not re.fullmatch(r'[\w-]{11}',row.get('id',''),re.ASCII):return
    if channel in ('PlayStation','Xbox','Nintendo') and SYSTEMS.get(g['platform'])!=channel:return
    if not re.search(r'\b(trailer|gameplay|game play|walkthrough)\b',title,re.I):return
    if re.search(r'\b(teaser|commercial|cinematic|story trailer|live action|pre.order|DLC|TV spot|accolades)\b',title,re.I):return
    text=' '+key(title)+' '
    if ' '+key(g['name'])+' ' not in text:return
    for marker in ('remake','remastered','hd','definitive edition','deluxe edition'):
        if ' '+marker+' ' in text and marker not in key(g['name']):return
    markers=set(re.findall(r'\b(?:ps[1-5]|xbox 360|xbox one|xbox series|wii u|wii|switch 2|switch|pc)\b',text))
    platform=g['platform'].lower().removeprefix('nintendo ')
    if platform not in markers:return
    rest=text.split(' '+key(g['name'])+' ',1)[1]
    if re.match(r'(?:plus|[0-9]+(?! minutes?\b)|ii|iii|iv|v|vi|vii|viii|ix|x|part [0-9ivx]+)\b',rest):return
    if re.search(r'\b(add on|expansion|season pass)\b',text):return
    return dict(video=row['id'],title=title,channel=channel,channel_id=row['channel_id'],
                explicit=bool(markers),gameplay='gameplay' in text,duration=row.get('duration'))

def search(home,g):
    if g['platform'] not in SYSTEMS:return []
    file=home/'trailers'/(g['id']+'.json')
    if file.exists() and time.time()-file.stat().st_mtime<604800:
        cache=json.loads(file.read_text('utf8'))
        if cache['name']==g['name']:
            return [item for item in cache['items'] if candidate(g,dict(item,id=item['video']))]
    query='ytsearch20:'+g['name']+' '+g['platform']+' gameplay trailer official'
    raw=subprocess.check_output(['yt-dlp','--no-warnings','--flat-playlist','--dump-json',query],
          encoding='utf8',timeout=45,creationflags=subprocess.CREATE_NO_WINDOW,stderr=subprocess.PIPE)
    items=[item for line in raw.splitlines() if (item:=candidate(g,json.loads(line)))]
    items.sort(key=lambda x:(x['gameplay'],x['explicit'],(x['duration'] or 0)>=CLIP),reverse=True)
    save(file,dict(name=g['name'],platform=g['platform'],items=items))
    return items

def best_start(ff,src,duration,previous=None):
    # Sample at 2 fps. Favour sustained motion, penalize fades, cards and abrupt cuts.
    span=max(0,duration-CLIP)
    if not span:return 0
    raw=subprocess.check_output([ff,'-v','error','-i',str(src),'-an','-vf','fps=2,scale=96:54,format=gray',
        '-f','rawvideo','-'],creationflags=subprocess.CREATE_NO_WINDOW)
    scores=[0]
    last=None
    size=96*54
    for i in range(0,len(raw)-size+1,size):
        frame=Image.frombytes('L',(96,54),raw[i:i+size])
        if last is not None:
            motion=ImageStat.Stat(ImageChops.difference(frame,last)).mean[0]
            contrast=ImageStat.Stat(frame).stddev[0]
            scores.append(scores[-1]+(-3 if contrast<18 or motion<2 or motion>48 else min(1,motion/8)))
        last=frame
    def score(t):
        start=int(2*t)
        return scores[min(len(scores)-1,start+2*CLIP)]-scores[start]-max(0,5-t)-max(0,7-span+t)
    choices=[i/2 for i in range(int(span*2)+1) if i<len(scores)]
    if previous is not None:
        choices=[t for t in choices if abs(t-previous)>=min(15,span/2)]
    return max(choices,key=score) if choices else (span if previous==0 else 0)
