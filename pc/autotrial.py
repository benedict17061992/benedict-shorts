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
        or not 0<float(out['format']['duration'])<=65.3):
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
        return dict(stock=len(self.stock()),stockNames=[i['label'] for i in self.stock()],
            building=d.get('building',{}).get('label'),backup=list(d.get('backup',{}).values()),storage=storage,times=times,paused=d.get('paused',False),alert=d.get('alert'),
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

    def stock(self):
        return self.data.setdefault('stock',[])

    def reserved(self,gid):
        return any(x.get('gid')==gid for x in self.stock()+[self.data.get('building',{}),self.data.get('job',{})])

    def park(self,job,reason):
        d=self.data
        if 'yt-dlp' in reason:reason='Falha no download do canal'
        row=dict(gid=job['gid'],label=job['label'],time=stamp(time.time()),error=reason[:200],
                 phase=job.get('phase'),media=job.get('media'),container=job.get('receipt',{}).get('container'))
        d.setdefault('backup',{})[job['gid']]=row
        d.setdefault('skipped',{})[job['gid']]=time.time()+86400
        d['failures_log']=([row]+d.get('failures_log',[]))[:40]
        self.e.log('Em revisão · '+job['label']+' · '+reason[:100])

    def produce(self):
        e=self.e
        d=self.data
        with e.lock:
            if not self.options() or d.get('paused') or e.busy:return 15
            item=d.get('building')
            if not item:
                if len(self.stock())>=12:return 15
                if shutil.disk_usage(e.HOME).free<5*1024**3:
                    e.log('Produção aguardando espaço. Fila de publicação ativa.')
                    return 120
                pool=self.eligible()
                if not pool:return 180
                g=random.choice(pool)
                item=dict(gid=g['id'],label=e.details(g)['name']+' · '+g['platform'],phase='render')
                d['building']=item
                self.save()
            gid=item['gid']
        try:
            if e.state['games'].get(gid,{}).get('state')!='generated':
                if not e.render(e.game(gid),False,worker=True):raise ValueError(e.status)
            self.check(item)
        except Exception as exc:
            with e.lock:
                self.park(item,str(exc) if isinstance(exc,ValueError) else type(exc).__name__)
                d.pop('building',None)
                self.save()
            return 15
        with e.lock:
            self.stock().append(dict(gid=gid,label=item['label']))
            d.pop('building',None)
            self.save()
        return 2

    def recover_transport(self):
        # Reclaim only pre-publication failures caused by tunnel provisioning.
        d=self.data
        with self.e.lock:
            changed=False
            for gid,row in list(d.get('backup',{}).items()):
                if len(self.stock())>=12:break
                if row.get('phase')!='upload' or row.get('error')!='Túnel indisponível':continue
                if self.reserved(gid) or self.e.state['games'].get(gid,{}).get('state')!='generated':continue
                try:self.check(row)
                except (ValueError,KeyError,OSError,subprocess.SubprocessError,StopIteration):continue
                self.stock().append(dict(gid=gid,label=row['label']))
                del d['backup'][gid]
                d.get('skipped',{}).pop(gid,None)
                changed=True
            if changed:self.save()

    def refill(self):
        while True:
            try:delay=self.produce()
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
            self.data.pop('job')
            self.deadline=0
            self.save()

    def eligible(self):
        e=self.e
        used=e.published()
        used.update(e.pair(g) for g in e.GAMES if g['id'] in e.state.get('prior_channel_matches',{})
                    or e.state['games'].get(g['id'],{}).get('file'))
        skipped=self.data.get('skipped',{})
        return [g for g in e.GAMES if g['videos'] and g['id'] not in self.data.get('backup',{}) and e.pair(g) not in used
                and skipped.get(g['id'],0)<time.time()
                and all(e.details(g).get(f) for f in ('year','publisher','developer'))]

    def create(self,slot):
        e=self.e
        if shutil.disk_usage(e.HOME).free<5*1024**3:
            self.alert('Pouco espaço no notebook. Fila pausada.')
            return
        with e.lock:
            pool=self.eligible()
            if not pool:
                self.alert('Sem gameplay elegível com ficha completa. Confira a lista.')
                return
            g=random.choice(pool)
            gid=g['id']
            self.data['job']=dict(slot=slot,gid=gid,phase='render',
                label=e.details(g)['name']+' · '+g['platform'])
            self.save()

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
        if job['phase']=='render':
            self.step='Preparando · '+job['label']
            if not e.render(e.game(gid),False,worker=True):
                with e.lock:
                    self.data.setdefault('skipped',{})[gid]=time.time()+86400
                    failed=dict(time=stamp(time.time()),label=job['label'],error=e.status[:220])
                    self.data['failures_log']=([failed]+self.data.get('failures_log',[]))[:20]
                    self.data.pop('job')
                    self.data['failures']=self.data.get('failures',0)+1
                    if self.data['failures']>=3:
                        self.deadline=time.time()+180
                        self.data['failures']=0
                        self.save()
                        e.log('Geração indisponível. Nova tentativa em 3 min.')
                    else:self.save()
                return
            self.data['failures']=0
            job.update(phase='upload')
            with e.lock:self.save()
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
            d['history']=[row]+[h for h in d.get('history',[]) if h['media']!=row['media']][:99]
            d['last']=job['slot']
            d.pop('job')
            self.save()
            e.log('Publicado no Instagram · '+job['label'])


    def tick(self):
        e=self.e
        times=self.options()
        now=time.time()
        if not e.busy and not self.data.get('building') and now>=self.next_cleanup:
            self.next_cleanup=now+3600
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
            if d.get('paused') or e.busy or now<self.deadline:return
            job=d.get('job')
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
            if not slot or slot-now>lead:return
            if job and job['phase']!='verify':
                if now>job.get('until',slot+GRACE) or dt.datetime.fromtimestamp(slot,BRT).strftime('%H:%M') not in times:
                    d['last']=slot
                    following=next_slot(times,now,slot)
                    if following and job['phase']=='upload' and job.get('retries') and not job.get('rolled'):
                        job.update(slot=following,retries=0,rolled=True)
                        job.pop('until',None)
                        job.pop('retry_note',None)
                    else:
                        self.park(job,'Janela de envio encerrada')
                        d.pop('job')
                    self.save()
                    e.log('Horário encerrado. Fila ativa para o próximo horário.')
                    return
                if job['phase']=='ready' and now<slot:return
            if not job:
                if self.take_stock(slot):
                    job=d['job']
                    if extension.get('slot')==slot:job['until']=extension['until']
                elif getattr(self,'prefetch',False) or d.get('building'):return
            e.busy=True
        try:
            if not job:
                self.create(slot)
                job=d.get('job')
                if not job:return
            if job['phase']=='render' and e.state['games'].get(job['gid'],{}).get('state')=='generated':
                # A crash can occur between committing the MP4 record and saving the queue.
                self.check(job)
                job.update(phase='upload')
                with e.lock:self.save()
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

    def loop(self):
        import threading
        self.prefetch=True
        try:self.recover_transport()
        except Exception as exc:self.e.log('Verificar reserva · '+type(exc).__name__)
        threading.Thread(target=self.refill,daemon=True).start()
        while True:
            try:self.tick()
            except Exception:
                self.e.log('Erro na fila. Nova tentativa em 30 s.')
                time.sleep(25)
            time.sleep(5)
