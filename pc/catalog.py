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
        if p.get('watch'):continue
        result=subprocess.check_output(['yt-dlp','--encoding','utf-8','--flat-playlist','--print','%(id)s | %(playlist_title)s | %(title)s',p['url']],encoding='utf8')
        if not result.strip():raise ValueError('Playlist vazia')
        lines.extend(result.splitlines())
    tmp=target.with_suffix('.tmp')
    tmp.write_text(json.dumps(parse(lines)),encoding='utf8')
    tmp.replace(target)

def identity(name):
    n=unicodedata.normalize('NFKD',name.casefold())
    for i,roman in enumerate(('ii','iii','iv','v','vi','vii','viii','ix','x'),2):
        if n.endswith(' '+roman):n=n[:-len(roman)]+str(i)
    n=re.sub(r'^gta\b','grand theft auto',n)
    n=re.sub(r'^grand theft auto (?:iv|4)\b','grand theft auto 4',n)
    n=re.sub(r'^grand theft auto (?:v|5)\b','grand theft auto 5',n)
    return ''.join(c for c in n if c.isalnum()) or name

def merge(videos,records):
    result={g['id']:dict(g) for g in videos}
    pairs={(g['platform'],identity(g['name'])):g for g in result.values()}
    for platform,page,name,year,publisher,developer in records:
        pair=(platform,identity(name))
        if pair not in pairs:
            key='w'+hashlib.sha256('|'.join(pair).encode()).hexdigest()[:16]
            pairs[pair]=result[key]=dict(id=key,name=name,platform=platform,
                tag=platform.replace(' ',''),videos=[],cover='')
        g=pairs[pair]
        if 'wiki' in g:continue
        g['wiki']=page
        for k,v in [('year',year),('publisher',publisher),('developer',developer)]:
            if not g.get(k):g[k]=v
    return sorted((g for g in result.values() if g['platform'].casefold()!='mobile'),
                  key=lambda g:(g['platform'],identity(g['name'])))
