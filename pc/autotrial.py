"""One persistent Instagram queue, owned by the local panel process."""
import datetime as dt
import hashlib
import json
import random
import re
import shutil
import subprocess
import time
import trial
import maintenance
import channel_download
import daily
from gameplay import CLIP

BRT=dt.timezone(dt.timedelta(hours=-3))
LEAD=3600
GRACE=900


def next_slot(times,now,last):
    date=dt.datetime.fromtimestamp(now,BRT).date()
    for day in (date,date+dt.timedelta(days=1)):
        for hm in sorted(set(times)):
            when=dt.datetime.combine(day,dt.time.fromisoformat(hm),BRT).timestamp()
            if when>last and when>=now:
                return when
    return None


def stamp(t):
    return dt.datetime.fromtimestamp(t,BRT).strftime('%d/%m %H:%M')


def verify_media(e,path):
    out=json.loads(subprocess.check_output([e.PROBE,'-v','error','-show_streams','-show_format',
        '-of','json',str(path)],creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),timeout=30))
    video=next(s for s in out['streams'] if s['codec_type']=='video')
    if ((video['width'],video['height'],video['r_frame_rate'])!=(1080,1920,'60/1')
        or not any(s['codec_type']=='audio' for s in out['streams'])
        or not 0<float(out['format']['duration'])<=CLIP + .3):
        raise ValueError('Vídeo fora do padrão')


class Queue:
    def __init__(self,e):
        self.e=e
        self.path=e.HOME/'trials-queue.json'
        self.data=e.read(self.path,{})
        self.step=''
        self.deadline=self.data.get('transport_until',0)
        self.next_cleanup=0

    def save(self):
        self.e.write(self.path,self.data)

    def options(self):
        cfg=self.e.config.get('trials',{})
        times=cfg.get('times',[])
        if cfg.get('temporary_link') is not True or not times:return []
        if any(not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',x) for x in times):return []
        return sorted(set(times))

    def alert(self,text):
        with self.e.lock:
            self.data.update(alert=text,paused=True)
            self.save()
            self.e.log(text)

    def toggle(self,pause):
        with self.e.lock:
            if not pause and self.data.get('job',{}).get('phase')=='sending':
                raise ValueError('Envio incerto. Confira a publicação antes de retomar.')
            if not pause and self.data.get('alert') and self.e.busy:
                raise ValueError('Aguarde o fim da verificação.')
            self.data['paused']=pause
            if not pause:
                self.data.pop('alert',None)
                self.data['failures']=0
            self.save()

    def summary(self):
        d=self.data
        times=self.options()
        job=d.get('job',{})
        when=job.get('slot') or next_slot(times,time.time(),d.get('last',0))
        space=shutil.disk_usage(self.e.HOME).free/1024**3
        storage=f'{space:.1f} GB livres · {d.get("freed",0)/1024**2:.0f} MB liberados pelo app'
        if self.download_wait():storage+=' · '+self.download_wait()
        extra=d.get('extra',{})
        progress={'render':'Produzindo','upload':'Enviando','ready':'Pronto','sending':'Publicando','verify':'Verificando'}
        extra_text=(progress.get(extra.get('phase'),'')+' · '+extra.get('label','')+
                    (' · '+extra['retry_note'] if extra.get('retry_note') else '')) if extra else ''
        return dict(extra=extra_text,batch=daily.summary(d,stamp),stock=len(self.stock()),stockNames=[i['label'] for i in self.stock()],
            building=d.get('building',{}).get('label'),backup=[self.review_item(row) for row in d.get('backup',{}).values()],storage=storage,times=times,paused=d.get('paused',False),alert=d.get('alert'),
            next=stamp(when) if when else '',step=self.step or (job.get('retry_note','') if self.deadline>time.time() else '') or ('Pronto para publicar · ' if job.get('phase')=='ready' else '')+job.get('label',''),
            history=d.get('history',[])[:8],current=job.get('gid'),skipped=len(d.get('skipped',{})))

    def defer_transport(self,job,exc):
        with self.e.lock:
            d=self.data
            count=min(5,d.get('transport_errors',0)+1)
            delay=min(1800, (300 if isinstance(exc,trial.RateLimited) else 90)*2**(count-1))
            self.deadline=time.time()+delay
            d.update(transport_errors=count,transport_until=self.deadline)
            job['retries']=job.get('retries',0)+1
            job['retry_note']=f'{exc} · nova tentativa {stamp(self.deadline)}'
            self.save()
            self.e.log(job['retry_note'])

    def download_wait(self):
        until=self.data.get('download_until',0)
        if until>time.time():
            return self.data['download_reason']+' · nova tentativa '+stamp(until)
        return ''

    def download_failed(self,reason,video,*,stock=False):
        with self.e.lock:
            d=self.data
            count=min(6,d.get('download_errors',0)+1)
            d['download_errors']=count
            if stock:
                item=d['building']
                final=bool(item.get('retry_video'))
                item['retry_video']=video
                item['download_state']='rotate' if final else 'wait'
                delay=300
                if final:
                    d['failed_games']=d.get('failed_games',0)+1
                    delay=3600 if d['failed_games']>=3 else 0
                if reason==channel_download.LIMIT:delay=3600
                d.update(download_reason=reason or 'Falha no download do canal',
                         download_until=time.time()+delay)
            elif reason or count>=2:
                delay=min(3600,300*2**(count-1))
                d.update(download_reason=reason or 'Falhas consecutivas no download',
                         download_until=time.time()+delay)
            event=dict(time=stamp(time.time()),video=video,reason=reason or 'Falha no download')
            d['download_log']=([event]+d.get('download_log',[]))[:30]
            self.save()

    def download_ok(self):
        with self.e.lock:
            if self.data.get('download_errors'):
                for k in ('download_until','download_errors','download_reason','failed_games'):
                    self.data.pop(k,None)
                self.save()

    def stock(self):
        return self.data.setdefault('stock',[])

    def replace_failed_upload(self,job):
        # 2207077 is ambiguous. Try one other game, never drain the stock.
        d=self.data
        if (job.get('phase')!='upload' or job.get('retries',0)<4
                or '2207077' not in job.get('retry_note','') or not self.stock()
                or job.get('attempt') or job.get('media') or d.get('replaced_slot')==job['slot']):
            return
        self.park(job,job['retry_note'].split(' · nova tentativa')[0])
        d['replaced_slot']=job['slot']
        timing={k:job[k] for k in ('slot','until') if k in job}
        job.clear()
        job.update(self.stock().pop(0),phase='upload',**timing)
        self.save()

    def reserved(self,gid):
        return any(x.get('gid')==gid for x in self.stock()+self.data.get('later',[])+[self.data.get('waiting_download',{}),self.data.get('building',{}),self.data.get('extra',{}),self.data.get('job',{})])

    def park(self,job,reason):
        d=self.data
        if 'yt-dlp' in reason:reason='Falha no download do canal'
        row=dict(gid=job['gid'],label=job['label'],time=stamp(time.time()),error=reason[:200],
                 phase=job.get('phase'),media=job.get('media'),container=job.get('receipt',{}).get('container'))
        if job.get('extra'):row['extra']=True
        if job.get('attempt'):row['attempt']=True
        if row['phase'] in ('upload','render','opening'):
            row['retry_after']=time.time()+3600
        d.setdefault('backup',{})[job['gid']]=row
        d.setdefault('skipped',{})[job['gid']]=time.time()+86400
        d['failures_log']=([row]+d.get('failures_log',[]))[:40]
        self.e.log('Em revisão · '+job['label']+' · '+reason[:100])

    def rotate_download(self,item):
        d=self.data
        gid=item['gid']
        if item.get('repair') or self.e.state['games'].get(gid,{}).get('file'):
            item['phase']='opening'
            self.park(item,'Falha no download do canal')
        else:
            d.setdefault('skipped',{})[gid]=time.time()+3600
        d.pop('building',None)
        self.save()
        self.e.log('Download adiado por 1 h: '+item['label'])
        return 2

    def produce(self):
        e=self.e
        d=self.data
        with e.lock:
            if not self.options() or d.get('paused') or e.busy:return 15
            item=d.get('building')
            if item and item.get('download_state')=='rotate':return self.rotate_download(item)
            if item and item.get('download_state')=='wait':
                d['waiting_download']=d.pop('building')
                item=None
                self.save()
            if not item:
                if len(self.stock())>=12:return 15
                if shutil.disk_usage(e.HOME).free<5*1024**3:
                    e.log('Produção aguardando espaço. Fila de publicação ativa.')
                    return 120
                if self.recover_transport():return 2
                if self.download_wait():return 15
                item=d.pop('waiting_download',None)
                if item:
                    item.pop('download_state',None)
                    if not item.get('retry_video') and d.get('download_log'):
                        video=d['download_log'][0]['video']
                        if video in e.game(item['gid'])['videos']:item['retry_video']=video
                retry=None if item else self.candidate('render')
                if retry:
                    gid=retry['gid']
                    item=dict(gid=gid,label=retry['label'],phase='render',
                              repair=retry['phase']=='opening' or bool(e.state['games'].get(gid,{}).get('file')))
                    self.reclaim(retry)
                elif not item:
                    pool=self.eligible()
                    if not pool:return 180
                    g=random.choice(pool)
                    item=dict(gid=g['id'],label=e.details(g)['name']+' · '+g['platform'],phase='render')
                d['building']=item
                self.save()
            gid=item['gid']
        try:
            if item.get('repair') or e.state['games'].get(gid,{}).get('state')!='generated':
                for attempt in range(3):
                    if e.render(e.game(gid),bool(item.get('repair')),worker=True):break
                    if not any(t in e.status for t in ('Imagem uniforme','Fundo sem gameplay')) or attempt==2:
                        raise ValueError(e.status)
            self.check(item)
        except Exception as exc:
            with e.lock:
                if item.get('download_state')=='rotate':return self.rotate_download(item)
                if item.get('download_state')=='wait' or self.download_wait():
                    d['waiting_download']=d.pop('building')
                    self.save()
                    return 15
                if item.get('repair'):item['phase']='opening'
                self.park(item,str(exc) if isinstance(exc,ValueError) else type(exc).__name__)
                d.pop('building',None)
                self.save()
            return 15
        with e.lock:
            self.stock().append(dict(gid=gid,label=item['label']))
            d.pop('building',None)
            self.save()
        return 2

    def review_item(self,row):
        kind=self.retry_kind(row)
        reason=row['error']
        if 'yt-dlp' in reason:reason='Falha no download do canal'
        if kind=='upload':reason='Revalidar para envio pelo Drive'
        if row.get('phase')=='opening' and kind:reason='Escolher outro trecho'
        if kind and row.get('retry_after',0)>time.time():
            reason+=' · após '+stamp(row['retry_after'])
        return dict(gid=row['gid'],label=row['label'],error=reason,automatic=bool(kind))

    def retry_kind(self,row):
        gid=row['gid']
        if (row.get('extra') or row.get('attempt') or row.get('media') or row.get('container') or self.reserved(gid)
                or any(h.get('gid')==gid for h in self.data.get('history',[]))
                or self.data.get('recovered',{}).get(gid,0)>=2):
            return None
        phase,error=row.get('phase'),row.get('error','')
        if phase=='upload' and error in ('Túnel indisponível','Meta 2207077 · falha no envio',
                                         'Processamento interrompido (ERROR)'):
            return 'upload'
        if phase=='opening' or (phase=='render' and any(x in error for x in
                ('yt-dlp','Falha no download','Capa não encontrada','Imagem uniforme','Fundo sem gameplay'))):
            return 'render'

    def candidate(self,kind):
        rows=self.data.get('backup',{}).items()
        for gid,row in sorted(rows,key=lambda pair:pair[1].get('phase')!='opening'):
            if self.retry_kind(row)!=kind or row.get('retry_after',0)>time.time():continue
            try:
                g=self.e.game(gid)
                if (g.get('credit') or not g['videos'] or self.e.pair(g) in self.e.published()
                        or gid in self.e.state.get('prior_channel_matches',{})):continue
                if any(self.e.pair(g)==self.e.pair(self.e.game(x['gid'])) for x in
                       self.stock()+self.data.get('later',[])+[self.data.get('job',{})] if x.get('gid')):continue
            except (KeyError,StopIteration):continue
            return row

    def reclaim(self,row):
        gid=row['gid']
        counts=self.data.setdefault('recovered',{})
        counts[gid]=counts.get(gid,0)+1
        self.data['backup'].pop(gid)
        self.data.get('skipped',{}).pop(gid,None)

    def recover_transport(self):
        with self.e.lock:
            if len(self.stock())>=12 or self.data.get('paused') or self.e.busy:return
            row=self.candidate('upload')
            if not row:return
            gid=row['gid']
            try:
                _,path=self.check(row)
                from layout import verify_opening
                verify_opening(self.e.FF,path)
            except (ValueError,KeyError,OSError,subprocess.SubprocessError,StopIteration) as exc:
                row.update(phase='opening' if isinstance(exc,ValueError) and
                           ('quadro' in str(exc) or 'gameplay' in str(exc)) else 'inspect',
                           error='Conferir vídeo · '+type(exc).__name__)
                self.save()
                return
            self.reclaim(row)
            self.stock().append(dict(gid=gid,label=row['label']))
            self.save()
            self.e.log('Recuperado para a reserva · '+row['label'])
            return True

    def priority(self):
        """Run only in the refill thread. Never replace the normal schedule."""
        e,d=self.e,self.data
        now=time.time()
        with e.lock:
            times=self.options()
            if not times or d.get('paused') or e.busy or d.get('building'):return False
            job=d.get('extra')
            if self.download_wait() and (not job or job['phase']=='render'):return False
            if not job:
                for g in e.GAMES:
                    if not g.get('priority'):continue
                    gid=g['id']
                    if self.reserved(gid):continue
                    old=d.get('backup',{}).get(gid)
                    if old:
                        if not (old.get('extra') and old.get('phase')=='render'
                                and 'Dados pendentes' in old.get('error','')
                                and all(e.details(g).get(k) for k in ('year','publisher','developer'))):continue
                        d['backup'].pop(gid)
                    if any(x.get('video') in g['videos'] and x.get('state')=='published'
                           for x in e.state['games'].values()):continue
                    if e.pair(g) in e.published():continue
                    job=dict(gid=gid,label=g['name']+' · '+g['platform'],extra=True,phase='render')
                    d['extra']=job
                    self.save()
                    break
            if not job:return False
            if job.get('retry_at',0)>now:return False
            if job['phase']=='sending':
                self.park(job,'Envio incerto. Conferir no Instagram antes de repetir.')
                d.pop('extra')
                self.save()
                return False
            # Leave time for regular publication and its verification.
            slot=d.get('job',{}).get('slot') or next_slot(times,now-GRACE,d.get('last',0))
            if slot and slot-900<=now<=slot+GRACE:return False
            gid=job['gid']
            phase=job['phase']
            if phase!='render':e.busy=True
        try:
            if phase=='render':
                if e.state['games'].get(gid,{}).get('state')!='generated':
                    for _ in range(3):
                        if e.render(e.game(gid),False,worker=True):break
                        if not any(t in e.status for t in ('Imagem uniforme','Fundo sem gameplay')):
                            raise ValueError(e.status)
                    else:raise ValueError(e.status)
                self.check(job)
                with e.lock:
                    job.update(phase='upload',retries=0)
                    job.pop('retry_note',None)
                    self.save()
            elif phase=='upload':
                self.check(job)
                from layout import verify_opening
                verify_opening(e.FF,e.output_path(e.state['games'][gid]['file']))
                receipt=trial.prepare_game(e,gid,worker=True)
                with e.lock:
                    job.update(phase='ready',receipt=receipt,retries=0)
                    self.save()
            elif phase=='ready':
                job.update(slot=now,until=now+GRACE)
                self.publish(job)
            elif phase=='verify':
                token,_=trial.credentials()
                self.verify(job,token)
            else:raise ValueError('Estado desconhecido')
        except Exception as exc:
            with e.lock:
                if phase=='render' and self.download_wait():
                    job['retry_note']=self.download_wait()
                    self.save()
                    return True
                reason=str(exc)[:140] if isinstance(exc,(RuntimeError,ValueError)) else type(exc).__name__
                count=job.get('retries',0)+1
                if job['phase']=='sending' or count>=3:
                    self.park(job,'Conferir publicação no Instagram' if job['phase']=='sending' else reason)
                    d.pop('extra',None)
                else:
                    job.update(retries=count,retry_at=time.time()+count*300,retry_note=reason)
                self.save()
        finally:
            if phase!='render':
                with e.lock:
                    e.busy=False
                    self.step=''
        return True

    def refill(self):
        while True:
            try:delay=2 if self.priority() else self.produce()
            except Exception as exc:
                self.e.log('Falha na reserva · '+type(exc).__name__)
                delay=60
            time.sleep(delay)

    def take_stock(self,slot):
        if not self.stock():return False
        self.data['job']=dict(self.stock().pop(0),slot=slot,phase='upload')
        self.save()
        return True

    def isolate(self,job,reason):
        with self.e.lock:
            self.park(job,reason)
            if job['phase'] in ('sending','verify'):
                self.data['last']=job['slot']
                self.data['alert']='Conferir no Instagram · '+job['label']
            if job is self.data.get('job'):
                self.data.pop('job')
            else:
                self.data['later'].remove(job)
            self.deadline=0
            self.save()

    def eligible(self):
        e=self.e
        used=e.published()
        used.update(e.pair(g) for g in e.GAMES if g['id'] in e.state.get('prior_channel_matches',{})
                    or e.state['games'].get(g['id'],{}).get('file'))
        skipped=self.data.get('skipped',{})
        return [g for g in e.GAMES if g['videos'] and not g.get('priority') and g['id'] not in self.data.get('backup',{}) and e.pair(g) not in used
                and skipped.get(g['id'],0)<time.time()
                and all(e.details(g).get(f) for f in ('year','publisher','developer'))]

    def check(self,job):
        e=self.e
        g=e.game(job['gid'])
        info=e.state['games'][job['gid']]
        if (not g['videos'] or g.get('credit') or info.get('state')!='generated'
            or info.get('video') not in g['videos'] or e.pair(g) in e.published()):
            raise ValueError('Seleção mudou')
        path=e.output_path(info['file'])
        verify_media(e,path)
        return g,path

    def prepare(self,job):
        e=self.e
        gid=job['gid']
        if self.data.get('paused') or time.time()>job.get('until',job['slot']+GRACE):return
        self.check(job)
        self.step='Enviando à Meta · '+job['label']
        e.log(self.step)
        from layout import verify_opening
        verify_opening(e.FF,e.output_path(e.state['games'][gid]['file']))
        receipt=trial.prepare_game(e,gid,worker=True)
        with e.lock:
            self.data.pop('transport_until',None)
            self.data.pop('transport_errors',None)
            job.pop('retry_note',None)
            job.update(phase='ready',receipt=receipt,retries=0)
            self.save()
            e.log('Trial pronto para '+stamp(job['slot']))

    def publish(self,job):
        e=self.e
        g,path=self.check(job)
        r=job['receipt']
        token,ig=trial.credentials()
        if (r['ig']!=ig or r['account']!=trial.ACCOUNT or r['strategy']!='MANUAL'
            or r['share_to_feed'] is not False or r.get('published') is not False
            or r.get('attempt') or r['caption']!=e.caption(e.details(g))
            or r['filename']!=path.name or not r['container'].isdigit()):
            raise ValueError('Configuração de Trial inválida')
        with path.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=r['sha256']:raise ValueError('Vídeo alterado')
        from layout import verify_opening
        verify_opening(e.FF,path)
        if trial.graph(token,r['container'],fields='status_code')['status_code']!='FINISHED':
            raise ValueError('Contêiner indisponível')
        with e.lock:
            now=time.time()
            if self.data.get('paused') or not job['slot']<=now<=job.get('until',job['slot']+GRACE):return
            job.update(phase='sending',attempt=now)
            self.save()  # durable before POST: never retry an ambiguous submission
        self.step='Publicando Trial · '+job['label']
        post=trial.graph(token,ig+'/media_publish',payload={'creation_id':r['container']})
        if not post['id'].isdigit():raise ValueError('Resposta inesperada')
        with e.lock:
            job.update(phase='verify',media=post['id'])
            self.save()
        self.verify(job,token)

    def verify(self,job,token):
        e=self.e
        self.step='Verificando feed · '+job['label']
        post=trial.graph(token,job['media'],fields='username,permalink,is_shared_to_feed')
        if post.get('username')!=trial.ACCOUNT or type(post.get('is_shared_to_feed')) is not bool:
            raise ValueError('Destino não confirmado')
        feed=post['is_shared_to_feed']
        gid=job['gid']
        with e.lock:
            g=e.game(gid)
            info=e.state['games'][gid]
            info.update(state='published',identity=e.pair(g)[1],platform=g['platform'],
                        instagram=job['media'],feed=feed)
            e.write(e.STATE,e.state)
            row=dict(gid=gid,label=job['label'],time=stamp(job['attempt']),media=job['media'],
                     url=post['permalink'],feed=feed,created=job['attempt'])
            d=self.data
            row['confirmed']=time.time()
            row['sha256']=job.get('receipt',{}).get('sha256')
            d['history']=[row]+[h for h in d.get('history',[]) if h['media']!=row['media']][:99]
            if job.get('extra'):
                row['extra']=True
                d.pop('extra')
            else:
                d['last']=job['slot']
                d.pop('job')
            self.save()
            e.log('Publicado no Instagram · '+job['label'])


    def tick(self):
        e=self.e
        times=self.options()
        now=time.time()
        if not e.busy and not self.data.get('building') and self.data.get('extra',{}).get('phase')!='render' and now>=self.next_cleanup:
            self.next_cleanup=now+600
            try:
                freed=maintenance.sweep(e,self.data,now)
                if freed:
                    with e.lock:
                        self.data['freed']=self.data.get('freed',0)+freed
                        self.save()
            except OSError:
                self.next_cleanup=now+300
        if not times:return
        d=self.data
        if d.get('paused'):return
        with e.lock:
            if d.get('paused') or e.busy:return
            job=d.get('job')
            if now<self.deadline and not (job and job['phase']=='ready' and now>=job['slot']
                                         and not job.get('retry_note')):return
            if job and job['phase']=='sending':
                if job.get('slot') and job.get('gid'):
                    self.isolate(job,'Envio incerto após reinício. Não reenviar.')
                    return
                self.alert('Publicação incerta · '+job['label']+' · fila pausada para evitar repetição')
                return
            slot=job['slot'] if job else next_slot(times,now-GRACE,d.get('last',0))
            extension=d.get('extension',{})
            if not job and d.get('last',0)<extension.get('slot',0)<=now<extension.get('until',0):
                slot=extension['slot']
            if job and extension.get('slot')==slot:
                job['until']=extension['until']
            # Give a delayed upload extra time to recover from rate limits.
            # The publish step still enforces the original scheduled time.
            lead=3*3600 if job and job.get('rolled') else LEAD
            if not slot or (slot-now>lead and not daily.today(now,slot,BRT)):return
            if not job:job=daily.promote(self,slot)
            if job and job['phase']!='verify':
                if now>job.get('until',slot+GRACE) or dt.datetime.fromtimestamp(slot,BRT).strftime('%H:%M') not in times:
                    d['last']=slot
                    following=next_slot(times,now,slot)
                    if not d.get('later') and following and job['phase']=='upload' and job.get('retries') and not job.get('rolled'):
                        job.update(slot=following,retries=0,rolled=True)
                        job.pop('until',None)
                        job.pop('retry_note',None)
                    else:
                        self.park(job,'Janela de envio encerrada')
                        d.pop('job')
                    self.save()
                    e.log('Horário encerrado. Fila ativa para o próximo horário.')
                    return
                if job['phase']=='ready' and now<slot:
                    job=daily.select(self,now,times,BRT)
                    if not job:return
            if not job:
                if self.take_stock(slot):
                    job=d['job']
                    if extension.get('slot')==slot:job['until']=extension['until']
                else:return
            self.replace_failed_upload(job)
            e.busy=True
        try:
            if job['phase']=='verify':
                token,_=trial.credentials()
                self.verify(job,token)
            elif job['phase']=='ready':
                self.publish(job)
            else:
                self.prepare(job)
        except Exception as exc:
            phase=job.get('phase') if job else None
            reason=str(exc)[:130] if isinstance(exc,(ValueError,RuntimeError)) else type(exc).__name__
            if phase=='sending':
                self.isolate(job,'Envio incerto. Não reenviar.')
            elif phase=='upload' and isinstance(exc,trial.TransportError):
                self.defer_transport(job,exc)
            elif phase in ('upload','ready') and (isinstance(exc,ValueError) or
                    (self.stock() and (job.get('retries',0)>=1 or time.time()>=job['slot']-600))):
                self.isolate(job,reason)
            elif phase=='verify' and (isinstance(exc,ValueError) or job.get('retries',0)>=3):
                self.isolate(job,reason)
            elif phase in ('upload','verify','ready') and not isinstance(exc,ValueError):
                # Only retry before the publish POST, or read back a known media ID.
                count=job.get('retries',0)+1
                delay=min(180,30*2**min(count-1,3))
                self.deadline=time.time()+delay
                with e.lock:
                    job.update(retries=count,retry_note=f'Nova tentativa às {stamp(self.deadline)} · {reason}')
                    self.save()
                    e.log(job['retry_note'])
            else:
                self.alert(('Confira o feed · ' if phase=='verify' else 'Fila pausada · ')+reason)
        finally:
            with e.lock:
                self.step=''
                e.busy=False

    def restore_downloads(self):
        d=self.data
        if 'download_archive' in d:return
        e=self.e
        published=e.published()
        archive={}
        for gid,row in list(d.get('backup',{}).items()):
            if (row.get('error')!='Erro: Falha no download do canal' or row.get('phase')!='render'
                    or any(row.get(k) for k in ('extra','attempt','media','container'))
                    or self.reserved(gid) or gid in e.state.get('prior_channel_matches',{})
                    or any(h.get('gid')==gid for h in d.get('history',[]))):continue
            info=e.state['games'].get(gid,{})
            game=next((g for g in e.GAMES if g['id']==gid),None)
            if not game or info.get('file') or info.get('state')=='published' or e.pair(game) in published:continue
            archive[gid]=d['backup'].pop(gid)
            for key in ('skipped','recovered'):d.get(key,{}).pop(gid,None)
        d['download_archive']=archive
        self.save()

    def loop(self):
        import threading
        with self.e.lock:
            self.restore_downloads()
            d=self.data
            if (d.get('waiting_download') and d.get('download_errors',0)>=5
                    and d.get('download_reason')==channel_download.LOGIN and 'failed_games' not in d):
                d['download_until']=max(0,d.get('download_until',0)-3300)
                d['failed_games']=0
                self.save()
        threading.Thread(target=self.refill,daemon=True).start()
        while True:
            try:self.tick()
            except Exception:
                self.e.log('Erro na fila. Nova tentativa em 30 s.')
                time.sleep(25)
            time.sleep(5)
