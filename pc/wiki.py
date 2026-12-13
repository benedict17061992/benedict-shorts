from pathlib import Path
import os, requests, time, re, json
from lxml import html
from urllib.parse import quote,unquote
ROOT=Path(os.environ['LOCALAPPDATA'])/'BenedictShortsEngine'
CACHE=ROOT/'wiki'
PAGES={'PS1':'PlayStation','PS2':'PlayStation_2','PS3':'PlayStation_3','PS5':'PlayStation_5','Xbox':'Xbox','Xbox 360':'Xbox_360','Wii':'Wii','Nintendo Switch':'Nintendo_Switch','Nintendo Switch 2':'Nintendo_Switch_2','PC':'Windows','Mobile':'Android','iOS':'iOS'}
def fetch(slug):
    CACHE.mkdir(exist_ok=True)
    f=CACHE/(slug+'.html')
    if not f.exists():
        time.sleep(1)
        r=requests.get('https://en.wikipedia.org/wiki/'+slug,headers={'User-Agent':'BenedictShorts/1.0 (https://github.com/benedict17061992/benedict-shorts)'},timeout=55)
        r.raise_for_status()
        f.write_bytes(r.content)
    return html.fromstring(f.read_bytes().decode('utf8'))
def sources():
    for platform,name in PAGES.items():
        slug='List_of_'+name+'_games'
        doc=fetch(slug)
        prefix={'PS1':'List_of_PlayStation_(console)_games','PC':'Index_of_Windows_games'}.get(platform,slug)
        links={unquote(a.split('/')[-1].split('#')[0]) for a in doc.xpath('//a/@href')}
        parts=sorted(t for t in links if t.startswith(prefix+'_(') and t.endswith(')') and len(t)<len(prefix)+12)
        for page in parts or [slug]:
            yield ('Mobile' if platform=='iOS' else platform),page

def download():
    for platform,page in sources():
        try:
            doc=fetch(page)
            print(page,len(doc.xpath('//tr')),flush=True)
        except Exception as err:print('ERROR',err,flush=True)
def clean(cell):
    return ' '.join(re.sub(r'\[[^\]]+\]','',cell.text_content()).split())

def entries(page):
    doc=fetch(page)
    for table in doc.xpath('//table[contains(@class,"wikitable")]'):
        rows=table.xpath('.//tr')
        if len(rows)<3:continue
        header=[clean(c).lower() for c in rows[0].xpath('th|td')]
        if not header or header[0] not in ('title','game','name','game title'):continue
        dates=next((i for i,h in enumerate(header) if 'releas' in h or 'date' in h or 'year' in h),None)
        if dates is None:continue
        for el in table.xpath('.//sup|.//style|.//script|.//*[@style and contains(@style,"display:none")]'):el.drop_tree()
        for br in table.xpath('.//br'):br.tail=' / '+(br.tail or '')
        for row in rows[1:]:
            cells=row.xpath('td|th')
            if len(cells)<=dates or not row.xpath('td') or cells[0].get('colspan'):continue
            name=clean(cells[0]).split(' / ')[0].strip(' *†')
            if not name or name.lower() in ('title','game','key'):continue
            years=re.findall(r'(?<!\d)(?:19[7-9]\d|20[0-3]\d)(?!\d)',' '.join(clean(c) for c in cells[dates:dates+int(rows[0].xpath("th|td")[dates].get("colspan","1"))]))
            def field(prefix):
                return next((clean(cells[i]) for i,h in enumerate(header) if i<len(cells) and h.startswith(prefix)),'')
            yield name,min(years,default=''),field('publisher'),field('developer')

def build():
    result=[]
    for platform,page in sources():
        rows=list(entries(page))
        print(page,len(rows),rows[:1],flush=True)
        if not rows:raise ValueError(page)
        result.extend([platform,page,*r] for r in rows)
    tmp=ROOT/'wikipedia.tmp'
    tmp.write_text(json.dumps(result,ensure_ascii=False),encoding='utf8')
    tmp.replace(ROOT/'wikipedia.json')

if __name__=='__main__':build()
