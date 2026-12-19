"""Field-by-field checks for the specific release being rendered."""
import csv
import hashlib
import html
import json
import re
import time, threading
import unicodedata
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

import requests

FIELDS=('year','publisher','developer')
PLATFORMS={'PS':'PS1','PS2':'PS2','PS3':'PS3','X360':'Xbox 360','XB':'Xbox','Wii':'Wii','PC':'PC'}
OFFICIAL={
    # PlayStation Store and Wikipedia, 2026-12-18: prologue demo released Dec 17.
    ('PS5 Pro','STRANGER THAN HEAVEN'):(
        'https://store.playstation.com/en-us/product/JP0177-PPSA41114_00-DEMO000000000000',
        dict(year='2026',publisher='SEGA',developer='Ryu Ga Gotoku Studio')),
    ('PC',"ASSASSIN'S CREED SHADOWS"):(
        'https://quebec.ubisoft.com/en/assassins-creed-shadows-is-here/',
        {'year':'2025'}),
}

def key(name):
    # Deliberately keep edition markers, numbers and plus signs.
    title=unicodedata.normalize('NFKD',name.casefold()).replace('+',' plus ')
    title=''.join(c for c in title if not unicodedata.combining(c))
    title=re.sub(r"[’'™®]",'',title)
    title=re.sub(r'^gta\b','grand theft auto',title)
    title=re.sub(r'^grand theft auto iv\b','grand theft auto 4',title)
    title=re.sub(r'^grand theft auto v\b','grand theft auto 5',title)
    title=' '.join(re.findall(r'[^\W_]+',title))
    title=re.sub(r'^fifa (?:soccer |football )?(\d{2,4})$',r'fifa \1',title)
    for roman,arabic in [('ii','2'),('iii','3'),('iv','4'),('v','5'),('vi','6'),('vii','7'),('viii','8'),('ix','9')]:
        if title.endswith(' '+roman):return title[:-len(roman)]+arabic
    return title

def save(path,obj):
    path.parent.mkdir(exist_ok=True,parents=True)
    tmp=path.with_suffix(f'.{threading.get_ident()}.tmp')
    tmp.write_text(json.dumps(obj,ensure_ascii=False),encoding='utf8')
    tmp.replace(path)

def steam(name):
    base='https://store.steampowered.com/api/'
    params={'term':name,'l':'english','cc':'us'}
    r=requests.get(base+'storesearch/',params=params,timeout=6)
    r.raise_for_status()
    matches=[m for m in r.json().get('items',[]) if key(m['name'])==key(name)]
    if len(matches)!=1:return {}
    app=str(int(matches[0]['id']))
    r=requests.get(base+'appdetails',params={'appids':app,'l':'english','cc':'us'},timeout=6)
    r.raise_for_status()
    data=r.json()[app].get('data',{})
    if data.get('type')!='game' or not data.get('platforms',{}).get('windows') or key(data['name'])!=key(name):return {}
    if data.get('release_date',{}).get('coming_soon'):return {}
    # A Steam release may be later than the original PC release.
    return {'developer':', '.join(data.get('developers',[])),
            'publisher':', '.join(data.get('publishers',[])),
            'url':'https://store.steampowered.com/app/'+app+'/'}

def enrich(home,g):
    if g['platform']!='PC':return
    file=home/'audit'/'steam'/(hashlib.sha256(key(g['name']).encode()).hexdigest()+'.json')
    if file.exists() and time.time()-file.stat().st_mtime<2592000:return
    try:save(file,steam(g['name']))
    except (OSError,ValueError,TypeError,KeyError,AttributeError):pass

# Exact equivalents only. A studio and its parent company are different entities.
ALIASES={
    'scea':'Sony Computer Entertainment','scee':'Sony Computer Entertainment',
    'sony computer entertainment america':'Sony Computer Entertainment',
    'sony computer entertainment europe':'Sony Computer Entertainment',
    'sony computer entertainment japan':'Sony Computer Entertainment',
    'ea':'Electronic Arts','ea games':'Electronic Arts',
    'activision publishing':'Activision','ubisoft entertainment':'Ubisoft',
    'visual concepts entertainment':'Visual Concepts','neversoft entertainment':'Neversoft',
    'singletrac entertainment technologies':'SingleTrac','eurocom developments':'Eurocom',
    'electronic arts canada':'EA Canada','electronic arts black box':'EA Black Box',
    'electronic arts tiburon':'EA Tiburon','electronic arts montreal':'EA Montreal',
    'electronic arts redwood shores studio':'EA Redwood Shores',
    'ea digital illusions ce':'DICE','firebrand games and entertainment':'Firebrand Games',
    'codemasters software':'Codemasters',
}

def canonical(field,value):
    value=' '.join(str(value or '').split())
    if field=='year':
        return value if re.fullmatch(r'(19[7-9]\d|20\d\d)',value) and int(value)<=time.localtime().tm_year else ''
    if not value or len(value)>100 or key(value) in ('','unknown','none','tba','na','n a','various','tbd','unreleased'):return ''
    if re.search(r'\[|\]|\||https?://|\b(?:JP|EU|NA|WW|PAL):',value):return ''
    return ALIASES.get(key(value),value)

def decide(sources):
    result={}
    reasons={}
    for f in FIELDS:
        values={src:canonical(f,r.get(f)) for src,r in sources.items()}
        values={src:x for src,x in values.items() if x}
        counts=Counter(key(x) for x in values.values())
        verdict=''
        if 'Oficial' in values:
            verdict=values['Oficial']
        elif len(values)==1 and 'Wikipédia' in values:
            result[f]=values['Wikipédia']
            reasons[f]='Wikipédia (fonte única)'
            continue
        elif counts:
            winner,n=counts.most_common(1)[0]
            if n>=2 and n*2>len(values):
                verdict=next(x for x in values.values() if key(x)==winner)
        result[f]=verdict
        reasons[f]=('oficial' if 'Oficial' in values else 'confirmado' if verdict else
                    'divergente' if len(counts)>1 else 'fonte única' if values else 'sem dados')
    return result,reasons

def launchbox(home):
    from covers import SYSTEMS
    archive=home/'covers'/'Metadata.zip'
    if not archive.exists():return []
    file=home/'audit'/'launchbox.json'
    if file.exists() and file.stat().st_mtime>=archive.stat().st_mtime:
        return json.loads(file.read_text(encoding='utf8'))
    rows=[]
    tags=re.compile(rb'<(Platform|Name|ReleaseDate|ReleaseYear|Developer|Publisher)>([^<]+)</\1>')
    with zipfile.ZipFile(archive) as z,z.open('Metadata.xml') as stream:
        rest=b''
        while part:=stream.read(4194304):
            blocks=(rest+part).split(b'</Game>')
            rest=blocks.pop()
            for block in blocks:
                if b'<Game>' not in block:continue
                data={k:html.unescape(v.decode()) for k,v in tags.findall(block)}
                platform=SYSTEMS.get(data.get(b'Platform'))
                if platform and data.get(b'Name'):
                    rows.append([platform,data[b'Name'],data.get(b'ReleaseDate',data.get(b'ReleaseYear',''))[:4],
                                 data.get(b'Publisher',''),data.get(b'Developer','')])
            if b'<GameAlternateName>' in part or b'<GameImage>' in part:break
    if rows:save(file,rows)
    return rows

def supplemental(folder):
    file=folder/'ratings.csv'
    if file.exists():
        with file.open(encoding='utf-8-sig',errors='replace') as stream:
            for row in csv.DictReader(stream):
                platform=PLATFORMS.get(row['Platform'])
                if platform:yield 'VGChartz / Metacritic',platform,row['Name'],row['Year_of_Release'],row['Publisher'],row['Developer']
    for platform,filename in [('PS1','PlayStation.dat'),('PS2','PlayStation 2.dat')]:
        file=folder/filename
        if not file.exists():continue
        for block in file.read_text(encoding='utf8',errors='replace').split('\ngame (')[1:]:
            fields=dict(re.findall(r'^\s*(name|developer|publisher|releaseyear|region) "([^"]+)"',block,re.M))
            if fields.get('region')!='USA':continue
            name=fields.get('name','').split(' (USA)')[0]
            # US release year need not be first worldwide.
            yield 'Libretro USA',platform,name,'',fields.get('publisher',''),fields.get('developer','')

class Auditor:
    def __init__(self,home):
        self.home=home
        self.folder=home/'audit'
        self.index={}
        self.reports={}

    def build(self,games,wiki,save_report=True):
        wanted={('PS5' if g['platform']=='PS5 Pro' else g['platform'],key(g['name'])) for g in games}
        buckets=defaultdict(lambda:defaultdict(list))
        def add(src,platform,name,year,publisher,developer):
            pair=(platform,key(name))
            if pair in wanted and pair[1]:
                buckets[pair][src].append(dict(name=name,year=year,publisher=publisher,developer=developer))
        for platform,slug,*row in wiki:add('Wikipédia',platform,*row)
        for row in launchbox(self.home):add('LaunchBox',*row)
        for row in supplemental(self.folder):add(*row)
        self.index={p:{src:v[0] for src,v in group.items() if len(v)==1} for p,group in buckets.items()}
        self.reports={g['id']:self.check(g) for g in games if g['videos']}
        if save_report:self.persist()

    def check(self,g):
        name=g['name']
        pair=('PS5' if g['platform']=='PS5 Pro' else g['platform'],key(name))
        sources=dict(self.index.get(pair,{}))
        if g.get('article') and 'Wikipédia' not in sources:sources['Wikipédia']=g['article']
        if g['platform']=='PC':
            file=self.folder/'steam'/(hashlib.sha256(pair[1].encode()).hexdigest()+'.json')
            if file.exists():
                try:record=json.loads(file.read_text(encoding='utf8'))
                except (OSError,ValueError):record={}
                if record:sources['Steam']=record
        official=OFFICIAL.get((g['platform'],name.upper()))
        if g.get('videos')==['sQiHO0V1y6Y']:sources={}
        elif g['platform']=='PS5 Pro' and name.upper()=='STRANGER THAN HEAVEN':official=None
        if official:sources['Oficial']=dict(official[1],url=official[0])
        result,reasons=decide(sources)
        return dict(name=name,platform=g['platform'],values=result,reasons=reasons,sources=sources)

    def persist(self):
        save(self.folder/'report.json',self.reports)

    def apply(self,g,refresh=False):
        if not g.get('videos'):return g
        r=self.reports.get(g['id'])
        if refresh or not r or r['name']!=g['name'] or r['platform']!=g['platform']:
            if refresh:enrich(self.home,g)
            r=self.check(g)
            self.reports[g['id']]=r
            if refresh:self.persist()
        return {**g,**r['values'],'audit':r['reasons']}
