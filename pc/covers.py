"""Local cover lookup using the public LaunchBox metadata archive."""
import json, os, re, zipfile, zlib
from pathlib import Path
from collections import defaultdict
from xml.etree import ElementTree as ET
import requests
from PIL import Image
from io import BytesIO
import catalog

ROOT=Path(os.environ['LOCALAPPDATA'])/'BenedictShortsEngine'/'covers'
SYSTEMS={'Sony Playstation':'PS1','Sony Playstation 2':'PS2','Sony Playstation 3':'PS3',
         'Sony Playstation 5':'PS5','Microsoft Xbox':'Xbox','Microsoft Xbox 360':'Xbox 360',
         'Windows':'PC','Nintendo Wii':'Wii','Nintendo Switch':'Nintendo Switch',
         'Nintendo Switch 2':'Nintendo Switch 2','Android':'Mobile','Apple iOS':'Mobile'}
REGIONS=['North America','World','United States','Europe','United Kingdom','Australia','Oceania','Brazil','Japan']
INDEX=ROOT/'index.json'

def records(stream):
    tail=b''
    pattern=re.compile(rb'<(Game|GameAlternateName|GameImage)>.*?</\1>',re.S)
    while chunk:=stream.read(2**20):
        data=tail+chunk
        end=0
        for match in pattern.finditer(data):
            end=match.end()
            block=match[0]
            if match[1]==b'GameImage' and b'<Type>Box - Front</Type>' not in block:continue
            yield ET.fromstring(block)
        tail=data[end:] if end else data[-2**20:]

def build():
    ROOT.mkdir(exist_ok=True,parents=True)
    archive=ROOT/'Metadata.zip'
    if not archive.exists():
        tmp=archive.with_suffix('.part')
        with requests.get('https://gamesdb.launchbox-app.com/Metadata.zip',stream=True,timeout=90) as r:
            r.raise_for_status()
            with tmp.open('wb') as f:
                for part in r.iter_content(524288):f.write(part)
        tmp.replace(archive)
    games={}
    aliases=defaultdict(list)
    with zipfile.ZipFile(archive) as z,z.open('Metadata.xml') as xml:
        for row in records(xml):
            key=row.findtext('DatabaseID')
            if row.tag=='Game':
                platform=SYSTEMS.get(row.findtext('Platform'))
                if platform:
                    games[key]=[platform,row.findtext('Name'),(row.findtext('ReleaseDate') or '')[:4],[]]
            elif key in games:
                if row.tag=='GameAlternateName':
                    aliases[key].append(row.findtext('AlternateName'))
                else:
                    region=row.findtext('Region')
                    rank=REGIONS.index(region) if region in REGIONS else 10
                    games[key][3].append([rank,row.findtext('FileName'),row.findtext('CRC32')])
    titles=defaultdict(list)
    for k,(platform,name,year,art) in games.items():
        art.sort(key=lambda x:x[0])
        for title in [name,*aliases[k]]:
            if title:
                token=platform+'|'+catalog.identity(title)
                if k not in titles[token]:titles[token].append(k)
    tmp=INDEX.with_suffix('.tmp')
    tmp.write_text(json.dumps([games,titles],ensure_ascii=False),encoding='utf8')
    tmp.replace(INDEX)
    print(len(games),'games',sum(bool(v[3]) for v in games.values()),'with covers')

_index=None
def lookup(g):
    global _index
    if not INDEX.exists():return None
    if _index is None:_index=json.loads(INDEX.read_text(encoding='utf8'))
    games,titles=_index
    key=g['platform']+'|'+catalog.identity(g['name'])
    if key=='Xbox 360|shrekforeverafter':
        key+='thefinalchapter'
    ids=titles.get(key,[])
    candidates=[games[k] for k in ids]
    if len(candidates)>1 and g['year']:
        candidates=[c for c in candidates if c[2]==g['year']]
    if len(candidates)==1 and candidates[0][3]:return candidates[0]



def primary(g):
    entry=lookup(g)
    if not entry:return None
    for _,name,crc in entry[3][:5]:
        if not re.fullmatch(r'[a-zA-Z0-9_-]+\.(jpg|png|jpeg|webp)',name,re.I):continue
        path=ROOT/name
        try:
            if path.is_file():
                data=path.read_bytes()
            else:
                r=requests.get('https://images.launchbox-app.com/'+name,timeout=15)
                r.raise_for_status()
                data=r.content
            if crc and str(zlib.crc32(data))!=crc:continue
            with Image.open(BytesIO(data)) as im:
                if min(im.size)<140 or im.width>im.height*1.6:continue
                im.verify()
            if not path.exists():
                tmp=path.with_suffix('.part')
                tmp.write_bytes(data)
                tmp.replace(path)
            return path
        except (OSError,ValueError,SyntaxError):continue
    return None

LIBRETRO={'PS1':'Sony_-_PlayStation','PS2':'Sony_-_PlayStation_2',
          'PS3':'Sony_-_PlayStation_3','Xbox':'Microsoft_-_Xbox',
          'Xbox 360':'Microsoft_-_Xbox_360','Wii':'Nintendo_-_Wii'}

def index_libretro():
    ROOT.mkdir(exist_ok=True,parents=True)
    for platform,repo in LIBRETRO.items():
        out=ROOT/(repo+'.json')
        if out.exists():continue
        try:
            res=requests.get('https://api.github.com/repos/libretro-thumbnails/'+repo+'/git/trees/master?recursive=1',timeout=30)
            res.raise_for_status()
            titles=defaultdict(list)
            for item in res.json()['tree']:
                path=item['path']
                if not path.startswith('Named_Boxarts/') or not path.endswith('.png'):continue
                name=Path(path).stem
                region=re.search(r' \((USA|World|Europe|Australia|Japan|UK)(?:, [^)]*)?\)',name)
                if not region:continue
                title=name[:region.start()]
                if title.endswith(', The'):title='The '+title[:-5]
                rank=['USA','World','Europe','Australia','Japan','UK'].index(region[1])
                titles[catalog.identity(title)].append([rank,path])
            print(platform,len(titles),flush=True)
            if titles:out.write_text(json.dumps(titles),encoding='utf8')
        except requests.RequestException as error:print(error)

_extra={}
def secondary(g):
    repo=LIBRETRO.get(g['platform'])
    if not repo:return []
    path=ROOT/(repo+'.json')
    if not path.exists():return []
    if repo not in _extra:_extra[repo]=json.loads(path.read_text(encoding='utf8'))
    entries=_extra[repo].get(catalog.identity(g['name']),[])
    return ['https://raw.githubusercontent.com/libretro-thumbnails/'+repo+'/master/'+requests.utils.quote(path) for _,path in sorted(entries)]

def resolve(g):
    if g['platform']=='PS5 Pro':g=dict(g,platform='PS5')
    if g['platform']=='Nintendo Switch 2' and catalog.identity(g['name'])=='digimonstorytimestranger':
        target=ROOT/'digimon-time-stranger-switch2.jpg'
        try:
            if not target.exists():
                response=requests.get('https://www.4gamer.net/games/981/G098145/screenshot_3.jpg',timeout=15)
                response.raise_for_status()
                with Image.open(BytesIO(response.content)) as im:
                    if im.size!=(926,1500):return None
                    im.verify()
                target.write_bytes(response.content)
            return target
        except (OSError,requests.RequestException):pass
    import hashlib
    path=primary(g)
    if path:return path
    for url in secondary(g)[:3]:
        path=ROOT/(hashlib.sha256(url.encode()).hexdigest()+'.png')
        try:
            if path.exists():
                with Image.open(path) as im:im.verify()
                return path
            r=requests.get(url,timeout=12)
            r.raise_for_status()
            with Image.open(BytesIO(r.content)) as im:
                if im.format!='PNG' or min(im.size)<140:continue
                im.verify()
            tmp=path.with_suffix('.part')
            tmp.write_bytes(r.content)
            tmp.replace(path)
            return path
        except (OSError,ValueError,SyntaxError):continue
    return None

if __name__=='__main__':
    build()
    index_libretro()
