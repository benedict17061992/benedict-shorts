"""PS5 uploads are identified by YouTube ID, including variants and DLC."""
import json
import re
import subprocess
import time
from pathlib import Path
import catalog

CHANNEL='UCc73L9J95r0JKCTW6RZgW4A'
PILOT='sQiHO0V1y6Y'
INTERVAL=12*3600


def period(now):
    return int((now-3*3600)//INTERVAL)


def fetch(p):
    args=['yt-dlp','--flat-playlist','--no-cache-dir','--no-warnings','-J',p['url']]
    data=json.loads(subprocess.check_output(args,timeout=120,stderr=subprocess.DEVNULL,
                                            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)))
    if data.get('channel_id')!=CHANNEL or data.get('id')!=p['id'] or not data.get('entries'):
        raise ValueError('Playlist indisponível')
    return [(x['id'],x['title']) for x in data['entries']
            if x and x.get('channel_id')==CHANNEL and x.get('title') and re.fullmatch(r'[\w-]{11}',x.get('id',''))]


def integrate(db,platform,entries,legacy,records):
    if not entries:raise ValueError('Sem vídeos públicos')
    games=db.setdefault('games',{})
    first=platform not in db.setdefault('scans',{})
    occupied={g['id'] for g in games.values()}
    # Retain existing IDs, especially for already generated or published videos.
    owners={g['id']:records.get(g['id'],{}).get('video') or g['videos'][0]
            for g in legacy if g['platform']==platform and g['videos']}
    for video,title in entries:
        if video in games:continue
        g=catalog.parse([f'{video} | {platform} Gameplays | {title}'])[0]
        if not g['name']:continue
        if g['id'] in occupied or owners.get(g['id'],video)!=video:
            g.update(id='yt-'+video,variant=True)
        occupied.add(g['id'])
        g.update(watched=True,tag=platform.replace(' ',''))
        if video==PILOT:
            g['cover']='https://cdn.idealo.com/folder/Product/210883/4/210883435/s11_produktbild_max/stranger-than-heaven-ps5.jpg'
        if not first and platform=='PS5 Pro':g['priority']=True
        games[video]=g


def library(base,db):
    watched=db.get('games',{})
    if not watched:return base
    old=[g for g in base if g['platform'] not in db['scans']]
    return old+list(watched.values())


def scan(e):
    path=e.HOME/'ps-releases.json'
    db=e.read(path,{'scans':{},'games':{}})
    current=period(time.time())
    changed=False
    lists=json.loads(Path(__file__).with_name('playlists.json').read_text('utf-8-sig'))
    for p in lists['playlists']:
        platform=p.get('watch')
        if not platform or db['scans'].get(platform)==current:continue
        try:
            entries=fetch(p)
            integrate(db,platform,entries,e.GAMES,e.state['games'])
            db['scans'][platform]=current
            changed=True
        except (subprocess.SubprocessError,ValueError,KeyError,OSError):
            e.log('Verificação pendente · '+platform)
    if changed:
        # Retry incomplete launch metadata on each scheduled scan.
        for g in db['games'].values():
            if not g.get('priority') or g['videos']==[PILOT] or g.get('article'):continue
            if e.state['games'].get(g['id'],{}).get('state') in ('generated','published'):continue
            try:
                g['article']=ps_article(g)
                if g['article'].get('cover'):g['cover']=g['article']['cover']
            except (OSError,ValueError,ImportError):pass
        with e.lock:
            e.reload_catalog(db)
            e.write(path,db)
    return db


def watch(e):
    while True:
        try:
            db=scan(e)
            complete=all(db['scans'].get(p)==period(time.time()) for p in ('PS5','PS5 Pro'))
        except Exception as exc:
            e.log('Verificação PS5 · '+type(exc).__name__)
            complete=False
        now=time.time()
        time.sleep(max(1,min((period(now)+1)*INTERVAL+10800-now,300 if complete else 900)))


def ps_article(g):
    """Accept only an exact game title and a PS5 release with an unambiguous year."""
    from lxml import html
    import requests
    import audit
    url='https://en.wikipedia.org/wiki/'+requests.utils.quote(g['name'].replace(' ','_'),safe='')
    r=requests.get(url,timeout=12,headers={'User-Agent':'BenedictShorts/1.0 (https://github.com/benedict17061992/benedict-shorts)'})
    r.raise_for_status()
    doc=html.fromstring(r.content.decode('utf8'))
    for box in doc.xpath('//table[contains(@class,"infobox")]'):
        for el in box.xpath('.//sup|.//style|.//script'):el.drop_tree()
        titles=box.xpath('./caption|./tbody/tr/th[contains(@class,"infobox-above")]|./tr/th[contains(@class,"infobox-above")]')
        if not titles or audit.key(titles[0].text_content())!=audit.key(g['name']):continue
        row={}
        for tr in box.xpath('./tr|./tbody/tr'):
            if not tr.xpath('./th') or not tr.xpath('./td'):continue
            label=tr.xpath('./th')[0].text_content().lower().strip()
            row[label]=' '.join(' '.join(tr.xpath('./td')[0].itertext()).split())
        if 'PlayStation 5' not in row.get('platforms',row.get('platform','')):continue
        years=set(re.findall(r'\b20\d{2}\b',row.get('release','')))
        if len(years)!=1:continue
        data=dict(year=years.pop(),developer=row.get('developer',row.get('developers','')),
                  publisher=row.get('publisher',row.get('publishers','')),url=r.url)
        if not all(audit.canonical(k,data[k]) for k in audit.FIELDS):continue
        for link in box.xpath('.//td[contains(@class,"infobox-image")]//img/@src'):
            if link.startswith('//'):link='https:'+link
            if link.startswith('https://upload.wikimedia.org/') and 'logo' not in link.lower():
                data['cover']=link
                break
        return data
    return {}
