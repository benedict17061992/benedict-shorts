import re, unicodedata, hashlib, json, subprocess, sys
from pathlib import Path

def normalize(s):
    return re.sub('[^a-z0-9]', '', unicodedata.normalize('NFKD',s.casefold()).encode('ascii','ignore').decode())

def parse(lines):
    games={}
    for line in lines:
        video,playlist,title=line.strip().split(' | ',2)
        if not re.fullmatch('[A-Za-z0-9_-]{11}',video): continue
        platform=playlist.removesuffix(' Gameplays')
        if platform.startswith('Nintendo Switch'):
            platform='Nintendo Switch 2' if re.search('switch *2',title,re.I) else 'Nintendo Switch'
        name=re.split(r'\s*\||\s+Gameplay\b|\s+[-–] (?:Full )?Gameplay|\s+\((?:PS[1-5]|Xbox|PC|Wii|Switch)',title,flags=re.I)[0]
        year=re.search(r'\(((?:19|20)\d\d)\)',name)
        name=re.sub(r'\((?:19|20)\d\d\)|\s+#\d+.*','',name).strip(' -')
        if name.upper().startswith('GTA ONLINE:'): name='GTA Online'
        key=hashlib.sha256((platform+'|'+normalize(name)).encode()).hexdigest()[:16]
        g=games.setdefault(key,dict(id=key,name=name,platform=platform,tag=platform.replace(' ',''),year='',videos=[],cover='',publisher='',developer=''))
        if year:g['year']=year[1]
        if video not in g['videos']:g['videos'].append(video)
    return sorted(games.values(),key=lambda g:(g['platform'],g['name'].lower()))

def refresh(target):
    lists=json.loads(Path(__file__).with_name('playlists.json').read_text(encoding='utf-8-sig'))
    lines=[]
    for p in lists['playlists']:
        result=subprocess.check_output(['yt-dlp','--encoding','utf-8','--flat-playlist','--print','%(id)s | %(playlist_title)s | %(title)s',p['url']],encoding='utf8')
        if not result.strip():raise ValueError('Playlist vazia')
        lines.extend(result.splitlines())
    tmp=target.with_suffix('.tmp')
    tmp.write_text(json.dumps(parse(lines)),encoding='utf8')
    tmp.replace(target)
