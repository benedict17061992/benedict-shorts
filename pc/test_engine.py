"""Regression tests using a disposable engine profile and synthetic media."""
import importlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


class ShortsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name) / 'BenedictShortsEngine'
        home.mkdir()
        output = home / 'final'
        output.mkdir()
        cases = [dict(id=str(i), name='Example', year='1995', platform=platform,
                      tag=platform, videos=videos, publisher='', developer='', cover='')
                 for i, (platform, videos) in enumerate([
                     ('PS1', ['sourceA', 'sourceB']), ('PS2', ['other']), ('Xbox', [])])]
        for file, obj in [('config', dict(output=str(output))), ('catalog', cases)]:
            (home / (file+'.json')).write_text(json.dumps(obj), encoding='utf8')
        with patch.dict(os.environ, LOCALAPPDATA=tmp.name):
            spec = importlib.util.spec_from_file_location('isolated', Path(__file__).with_name('engine.py'))
            self.e = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.e)
        self.assertEqual(self.e.HOME, home)
        self.g = self.e.game('0')

    def test_daily_batch(self):
        import autotrial as q
        e=self.e
        e.config['trials']=dict(times=['09:00','13:00','18:00','22:00'],temporary_link=True)
        queue=q.Queue(e)
        queue.data['stock']=[dict(gid=str(i),label=str(i)) for i in range(5)]
        start=q.dt.datetime(2026,12,15,7,tzinfo=q.BRT).timestamp()
        def ready(job):
            job['phase']='ready'
            queue.save()
        with patch.object(q.time,'time',return_value=start-1) as clock,patch.object(queue,'prepare',side_effect=ready) as prep,patch.object(queue,'publish') as publish:
            queue.tick()
            prep.assert_not_called()
            clock.return_value=start
            for _ in range(6):queue.tick()
            publish.assert_not_called()
            self.assertEqual(prep.call_count,4)
            self.assertEqual(len(queue.stock()),1)
            self.assertEqual([j['time'][-5:] for j in queue.summary()['batch']],e.config['trials']['times'])
            self.assertTrue(queue.reserved('3'))
            clock.return_value=start+7200
            queue.tick()
            publish.assert_called_once_with(queue.data['job'])
            queue.data['last']=queue.data.pop('job')['slot']
            queue.save()
            queue=q.Queue(e)
            queue.tick()
            self.assertEqual(queue.data['job']['gid'],'1')
            self.assertEqual(len(queue.stock()),1)

    def test_recycle_verified_only(self):
        import maintenance,hashlib
        e=self.e
        p=e.OUT/'one.mp4'
        p.write_bytes(b'clip')
        info=e.state['games']['0']=dict(file=p.name,state='published',instagram='42')
        row=dict(gid='0',media='42',confirmed=100,sha256=hashlib.sha256(b'clip').hexdigest())
        d=dict(history=[row])
        with patch.object(maintenance,'recycle',side_effect=lambda f:f.unlink()) as trash:
            maintenance.recycle_published(e,d,86499)
            maintenance.recycle_published(e,dict(d,stock=[dict(gid='0')]),86500)
            maintenance.recycle_published(e,dict(d,backup={'0':{}}),86500)
            p.write_bytes(b'new')
            maintenance.recycle_published(e,d,86500)
            trash.assert_not_called()
            p.write_bytes(b'clip')
            maintenance.recycle_published(e,d,86500)
            trash.assert_called_once_with(p)
            self.assertNotIn('file',info)
            self.assertEqual(info['state'],'published')

    def test_timetable(self):
        import autotrial as q
        times=['09:00','13:00','18:00','22:00']
        t=q.dt.datetime(2026,12,14,8,45,tzinfo=q.BRT).timestamp()
        self.assertEqual(q.stamp(q.next_slot(times,t,0)),'14/12 09:00')
        self.assertEqual(q.stamp(q.next_slot(times,t,t+900)),'14/12 13:00')
        self.assertEqual(q.stamp(q.next_slot(times,t+14*3600,0)),'15/12 09:00')
        self.assertIsNone(q.next_slot([],t,0))

    def test_upload_recovery(self):
        import autotrial as q
        e=self.e
        e.config['trials']=dict(times=['09:00','13:00'],temporary_link=True)
        queue=q.Queue(e)
        slot=q.dt.datetime(2026,12,15,9,tzinfo=q.BRT).timestamp()
        job=dict(slot=slot,phase='upload',gid='0',label='Test',retries=2)
        queue.data['job']=job
        with patch.object(q.time,'time',return_value=slot) as clock, patch.object(queue,'prepare',side_effect=RuntimeError('link')), patch.object(queue,'publish') as publish:
            queue.tick()
            self.assertFalse(queue.data.get('paused'))
            self.assertEqual(job['retries'],3)
            clock.return_value=slot+1000
            queue.tick()
            self.assertEqual(job['slot'],slot+14400)
            publish.assert_not_called()

    def test_rolled_upload_can_prepare_but_not_publish_early(self):
        import autotrial as q
        e=self.e
        e.config['trials']=dict(times=['18:00'],temporary_link=True)
        queue=q.Queue(e)
        slot=q.dt.datetime(2026,12,15,18,tzinfo=q.BRT).timestamp()
        job=dict(slot=slot,phase='upload',gid='0',label='Game',rolled=True)
        queue.data['job']=job
        with patch.object(q.time,'time',return_value=slot-9000),patch.object(queue,'prepare') as prepare,patch.object(queue,'publish') as publish:
            queue.tick()
            prepare.assert_called_once_with(job)
            job['phase']='ready'
            queue.tick()
            publish.assert_not_called()

    def test_recovery_cutoff(self):
        import autotrial as q
        e=self.e
        e.config['trials']=dict(times=['13:00','18:00'],temporary_link=True)
        queue=q.Queue(e)
        slot=q.dt.datetime(2026,12,15,13,tzinfo=q.BRT).timestamp()
        queue.data.update(stock=[dict(gid='0',label='A')],extension=dict(slot=slot,until=slot+3600))
        with patch.object(q.time,'time',return_value=slot+1800) as clock,patch.object(queue,'prepare') as prep:
            queue.tick()
            self.assertEqual(prep.call_args.args[0]['until'],slot+3600)
            self.assertEqual(prep.call_args.args[0]['slot'],slot)
            clock.return_value=slot+3601
            queue.tick()
            self.assertEqual(prep.call_count,1)
            self.assertEqual(queue.summary()['next'],'15/12 18:00')

    def test_recover_tunnel_failures_only(self):
        import autotrial as q
        e=self.e
        queue=q.Queue(e)
        for gid,phase in [('0','upload'),('1','sending')]:
            e.state['games'][gid]=dict(state='generated')
            queue.park(dict(gid=gid,phase=phase,label='Test'),'Túnel indisponível')
        queue.data['backup']['0']['retry_after']=0
        with patch.object(queue,'check',return_value=(self.g,'clip.mp4')),patch('layout.verify_opening'):
            queue.recover_transport()
            queue.recover_transport()
        self.assertEqual(queue.stock(),[dict(gid='0',label='Test')])
        self.assertIn('1',queue.data['backup'])

    def test_one_media_substitution_per_slot(self):
        import autotrial as q
        queue=q.Queue(self.e)
        item=dict(gid='0',label='A',slot=99,phase='upload',retries=4,retry_note='Drive HTTP 429')
        queue.data.update(later=[item],stock=[dict(gid='1',label='B'),dict(gid='2',label='C')])
        queue.replace_failed_upload(item)
        self.assertEqual(item['gid'],'0')
        item.update(retry_note='Meta 2207077')
        queue.replace_failed_upload(item)
        self.assertEqual(queue.data['later'][0]['gid'],'1')
        self.assertIn('0',queue.data['backup'])
        item.update(retries=4,retry_note='Meta 2207077')
        queue.replace_failed_upload(item)
        self.assertEqual(len(queue.stock()),1)

    def test_transport_limit(self):
        import autotrial as q
        e=self.e
        e.config['trials']=dict(times=['09:00'],temporary_link=True)
        queue=q.Queue(e)
        slot=q.dt.datetime(2026,12,15,9,tzinfo=q.BRT).timestamp()
        queue.data.update(stock=[dict(gid='0',label='A'),dict(gid='1',label='B')])
        with patch.object(q.time,'time',return_value=slot),patch.object(queue,'prepare',side_effect=q.trial.RateLimited('429')) as prep:
            queue.tick()
            queue=q.Queue(e)
            queue.tick()
            self.assertEqual(prep.call_count,1)
            self.assertEqual(queue.deadline,slot+300)
            self.assertEqual(queue.data['job']['gid'],'0')
            self.assertEqual(len(queue.stock()),1)
            self.assertFalse(queue.data.get('paused'))

    def test_stock_substitution(self):
        import autotrial as q
        e=self.e
        e.config['trials']=dict(times=['09:00','13:00'],temporary_link=True)
        queue=q.Queue(e)
        slot=q.dt.datetime(2026,12,15,9,tzinfo=q.BRT).timestamp()
        queue.data.update(stock=[dict(gid='0',label='A'),dict(gid='1',label='B')])
        with patch.object(q.time,'time',return_value=slot),patch.object(queue,'prepare',side_effect=[RuntimeError('link'),None]) as prep:
            queue.tick()
            self.assertEqual(queue.data['backup']['0']['label'],'A')
            queue.tick()
            self.assertEqual(prep.call_args.args[0]['gid'],'1')
            self.assertEqual(queue.data['job']['slot'],slot)
            self.assertFalse(queue.data.get('paused'))

    def test_recover_only_before_publication(self):
        import autotrial as q
        queue=q.Queue(self.e)
        row=dict(gid='0',label='Test',phase='upload',error='Processamento interrompido (ERROR)')
        queue.data['backup']={'0':row}
        for key in ('attempt','media','container'):
            row[key]='42'
            self.assertIsNone(queue.candidate('upload'))
            row.pop(key)
        self.assertEqual(queue.candidate('upload'),row)
        self.assertTrue(queue.summary()['backup'][0]['automatic'])
        queue.data['history']=[{'gid':'0'}]
        self.assertIsNone(queue.candidate('upload'))
        queue.data['history']=[]
        queue.data['recovered']={'0':2}
        self.assertFalse(queue.summary()['backup'][0]['automatic'])
        self.assertIsNone(queue.candidate('upload'))

    def test_repair_render_and_cooldown(self):
        import autotrial as q
        e=self.e
        e.config['trials']=dict(times=['09:00'],temporary_link=True)
        queue=q.Queue(e)
        e.state['games']['0']=dict(state='generated',file='clip.mp4')
        row=dict(gid='0',label='Test',phase='opening',error='Imagem uniforme no quadro 1')
        queue.data['backup']={'0':row}
        e.status='Erro: Imagem uniforme no quadro 1'
        with patch.object(e,'render',side_effect=[False,True]) as render,patch.object(queue,'check'):
            queue.produce()
            self.assertEqual(render.call_count,2)
            self.assertTrue(render.call_args.args[1])
        self.assertEqual(len(queue.stock()),1)
        self.assertNotIn('0',queue.data['backup'])
        queue.park(dict(gid='1',label='Second',phase='render'),'Falha no download do canal')
        self.assertIsNone(queue.candidate('render'))
        queue.data['backup']['1']['retry_after']=0
        self.assertEqual(queue.candidate('render')['gid'],'1')

    def test_login_retry_same_source(self):
        import autotrial
        e=self.e
        queue=e.automation=autotrial.Queue(e)
        calls=[]
        def fetch(cmd,**kwargs):
            calls.append(cmd[-1])
            if len(calls)==1:
                kwargs['stderr'].write('ERROR: Sign in to confirm you are not a bot')
                raise subprocess.CalledProcessError(1,'yt-dlp')
            (e.CACHE/(cmd[-1].split('=')[-1]+'.mp4')).touch()
        with patch('subprocess.run',side_effect=fetch):
            self.assertTrue(e.source(self.g,False).exists())
        self.assertEqual(calls,[calls[0]]*2)
        self.assertFalse(queue.data.get('download_errors'))

    def test_download_block_preserves_candidate_and_schedule(self):
        import autotrial as q
        import channel_download
        e=self.e
        e.config['trials']=dict(times=['09:00'],temporary_link=True)
        queue=e.automation=q.Queue(e)
        item=dict(gid='0',label='Example',phase='render')
        queue.data.update(building=item,job=dict(gid='1',phase='ready',slot=123))
        def denied(*args,**kwargs):
            kwargs['stderr'].write('ERROR: Sign in to confirm you are not a bot')
            kwargs['stderr'].flush()
            raise subprocess.CalledProcessError(1,'yt-dlp')
        with patch.object(e,'render',side_effect=lambda g,*a,**kw:e.source(g,False)), patch('subprocess.run',side_effect=denied) as run,patch.object(q.time,'time',return_value=100):
            queue.produce()
            self.assertEqual(run.call_count,2)
            self.assertEqual(queue.data['download_until'],400)
            self.assertEqual(queue.data['waiting_download'],item)
            self.assertNotIn('0',queue.data.get('backup',{}))
            queue=q.Queue(e)
            for _ in range(10):
                queue.produce()
                self.assertFalse(queue.priority())
            self.assertEqual(run.call_count,2)
            self.assertEqual(queue.data['job']['phase'],'ready')
            self.assertFalse(queue.data.get('paused'))
        with patch.object(q.time,'time',return_value=401),patch.object(e,'render',return_value=True),patch.object(queue,'check'):
            queue.download_ok()
            queue.produce()
            self.assertEqual(queue.stock()[0]['gid'],'0')
            self.assertNotIn('waiting_download',queue.data)

    def test_rotate_after_third_download(self):
        import autotrial as q
        e=self.e
        e.config['trials']=dict(times=['09:00'],temporary_link=True)
        queue=e.automation=q.Queue(e)
        queue.data['building']=dict(gid='0',label='Example',phase='render')
        def deny(cmd,**kw):
            kw['stderr'].write('ERROR: Sign in to confirm you are not a bot')
            raise subprocess.CalledProcessError(1,'yt-dlp')
        with patch.object(e,'render',side_effect=lambda g,*a,**kw:e.source(g,False)), patch('subprocess.run',side_effect=deny) as run,patch.object(q.time,'time',return_value=100) as now:
            queue.produce()
            self.assertEqual(run.call_count,2)
            queue=e.automation=q.Queue(e)
            now.return_value=399
            queue.produce()
            self.assertEqual(run.call_count,2)
            now.return_value=401
            queue.produce()
            self.assertEqual(run.call_count,3)
            self.assertEqual(len({x.args[0][-1] for x in run.call_args_list}),1)
            self.assertNotIn('waiting_download',queue.data)
            self.assertNotIn('0',queue.data.get('backup',{}))
            self.assertFalse(queue.download_wait())
            with patch.object(e,'details',return_value=dict(year=1999,publisher='A',developer='B',name='Other')):
                self.assertNotIn(self.g,queue.eligible())
                queue.produce()
                self.assertEqual(queue.data['waiting_download']['gid'],'1')
                now.return_value=4002
                self.assertIn(self.g,queue.eligible())

    def test_restore_downloads_once(self):
        import autotrial as q
        queue=q.Queue(self.e)
        rows={str(i):dict(phase='render',error='Erro: Falha no download do canal') for i in range(3)}
        rows['2']['extra']=True
        queue.data.update(backup=rows,history=[dict(gid='1')],skipped={'0':10})
        queue.restore_downloads()
        self.assertEqual(set(rows),{'1','2'})
        self.assertFalse(queue.data['skipped'])
        self.assertIn('0',queue.data['download_archive'])
        rows['0']=dict(rows['1'])
        queue.restore_downloads()
        self.assertIn('0',rows)

    def test_download_backoff(self):
        import autotrial as q
        queue=q.Queue(self.e)
        with patch.object(q.time,'time',return_value=100):
            queue.download_failed('','first')
            self.assertFalse(queue.download_wait())
            for _ in range(10):queue.download_failed('','next')
            self.assertEqual(queue.data['download_until'],3700)
            queue.download_ok()
            self.assertFalse(queue.download_wait())

    def test_stock_limit(self):
        import autotrial as q
        e=self.e
        e.config['trials']=dict(times=['09:00'],temporary_link=True)
        queue=q.Queue(e)
        queue.data['stock']=[dict(gid=str(i),label='Item') for i in range(12)]
        with patch.object(e,'render') as render:
            queue.produce()
            render.assert_not_called()

    def test_queue(self):
        import autotrial as q
        e=self.e
        queue=e.automation=q.Queue(e)
        e.config['trials']=dict(times=['09:00'],temporary_link=True)
        e.state['metadata']={'0':dict(year='1995',publisher='Pub',developer='Dev')}
        start=q.dt.datetime(2026,12,14,8,45,tzinfo=q.BRT).timestamp()
        def render(g,*args,**kw):
            (e.OUT/'clip.mp4').write_bytes(b'test')
            e.state['games']['0']=dict(state='generated',video='sourceA',file='clip.mp4')
            return True
        receipt=dict(account='benedictplays',ig='123',strategy='MANUAL',share_to_feed=False,
                     published=False,caption=e.caption(e.details(self.g)),container='42',
                     filename='clip.mp4',sha256=q.hashlib.sha256(b'test').hexdigest())
        with patch.object(q.time,'time',return_value=start) as clock, patch.object(e,'render',side_effect=render), patch.object(q,'verify_media'), patch('layout.verify_opening'), patch.object(q.trial,'prepare_game',return_value=receipt), patch.object(q.trial,'credentials',return_value=('token','123')), patch.object(q.trial,'graph') as api:
            queue.produce()
            queue.tick()
            self.assertEqual(queue.data['job']['phase'],'ready')
            api.assert_not_called()
            queue=e.automation=q.Queue(e)
            queue.toggle(True)
            clock.return_value=start+900
            queue.tick()
            api.assert_not_called()
            queue.toggle(False)
            api.side_effect=[dict(status_code='FINISHED'),dict(id='55'),
                             dict(username='benedictplays',permalink='https://www.instagram.com/reel/abc/',is_shared_to_feed=True)]
            queue.tick()
            queue.tick()
            self.assertEqual(api.call_count,3)
            self.assertEqual(api.call_args_list[1].kwargs['payload'],dict(creation_id='42'))
            self.assertEqual(e.state['games']['0']['state'],'published')
            self.assertTrue(queue.data['history'][0]['feed'])
            self.assertFalse(queue.data['paused'])
            self.assertEqual(queue.eligible(),[])

    def test_only_verified_download(self):
        import maintenance
        e=self.e
        self.g['videos']=['testmovie01']
        src=e.CACHE/'testmovie01.mkv'
        src.write_bytes(b'original')
        final=e.OUT/'final.mp4'
        e.state['games']['0']=dict(source_file=src.name,video=src.stem,state='generated',file=final.name)
        self.assertEqual(maintenance.discard_download(e,'0'),0)
        final.write_bytes(b'invalid')
        self.assertEqual(maintenance.discard_download(e,'0'),0)
        with patch('autotrial.verify_media'),patch.object(e,'probe',return_value=65):
            e.state['games']['1']=dict(video=src.stem,file='shared.mp4')
            self.assertEqual(maintenance.discard_download(e,'0'),0)
            del e.state['games']['1']
            self.assertEqual(maintenance.discard_download(e,'0'),8)
            self.assertEqual(maintenance.discard_download(e,'0'),0)
        self.assertFalse(src.exists())
        self.assertTrue(final.exists())

    def test_cleanup(self):
        import maintenance, time
        e=self.e
        self.g['videos']=['ABCDEFGHIJK']
        e.game('1')['videos']=['12345678901']
        now=time.time()
        files=['ABCDEFGHIJK.f308.webm.part','ABCDEFGHIJK.mkv','12345678901.mp4.part',
               '12345678901.mp4','unrelated.webm.part','ZYXWVUTSRQP.webm.part']
        for name in files:
            p=e.CACHE/name
            p.write_bytes(b'abc')
            os.utime(p,(now-100000,now-100000))
        recent=e.CACHE/'ABCDEFGHIJK.mp4.part'
        recent.touch()
        (e.OUT/'output.mp4').touch()
        d={'job':{'gid':'1'}}
        e.busy=True
        self.assertEqual(maintenance.sweep(e,d,now),0)
        e.busy=False
        self.assertEqual(maintenance.sweep(e,d,now),3)
        self.assertFalse((e.CACHE/files[0]).exists())
        for name in files[1:]:self.assertTrue((e.CACHE/name).exists())
        self.assertTrue(recent.exists())
        self.assertTrue((e.OUT/'output.mp4').exists())

    def test_cover_before_download(self):
        e=self.e
        e.state['metadata']={'0':dict(year='1995',publisher='Pub',developer='Dev')}
        with patch('covers.resolve',return_value=None), patch.object(e,'source') as download:
            e.render(self.g,False,worker=True)
            self.assertIn('Capa',e.status)
            download.assert_not_called()

    def test_failed_render_moves_on(self):
        import autotrial as q, time
        e=self.e
        e.config['trials']=dict(times=[q.stamp(time.time()+300)[-5:]],temporary_link=True)
        queue=q.Queue(e)
        queue.data['building']=dict(gid='0',phase='render',label='Test')
        e.status='Erro: teste'
        with patch.object(e,'render',return_value=False),patch.object(q.trial,'graph') as api:
            queue.produce()
            api.assert_not_called()
        self.assertNotIn('job',queue.data)
        self.assertIn('0',queue.data['skipped'])
        self.assertEqual(queue.data['failures_log'][0]['error'],'Erro: teste')
        self.assertIn('Em revisão',e.status)

    def test_verify_after_restart(self):
        import autotrial as q,time
        e=self.e
        e.config['trials']=dict(times=['09:00'],temporary_link=True)
        e.state['games']['0']=dict(state='generated',file='example.mp4')
        queue=q.Queue(e)
        queue.data['job']=dict(slot=time.time()-3600,gid='0',phase='verify',media='55',attempt=time.time()-3600,label='Example')
        queue.save()
        queue=q.Queue(e)
        with patch.object(q.trial,'credentials',return_value=('local','123')), patch.object(q.trial,'graph',return_value=dict(username='benedictplays',permalink='https://www.instagram.com/reel/abc/',is_shared_to_feed=False)) as api:
            queue.tick()
            api.assert_called_once_with('local','55',fields='username,permalink,is_shared_to_feed')
        self.assertTrue(e.snapshot()[0]['done'])
        self.assertIn('MB',queue.summary()['storage'])
        self.assertNotIn('job',queue.data)

    def test_unknown_submission(self):
        import autotrial as q
        e=self.e
        e.config['trials']=dict(times=['09:00'],temporary_link=True)
        queue=q.Queue(e)
        queue.data['job']=dict(phase='sending',label='Example')
        with patch.object(q.trial,'graph') as api:
            queue.tick()
            api.assert_not_called()
            self.assertTrue(queue.data['paused'])

    def test_text(self):
        pro = dict(self.g, name='Stranger Than Heaven', platform='PS5 Pro', year='2026', tag='PS5Pro')
        self.assertEqual(self.e.caption(pro), 'Stranger Than Heaven | PlayStation 5 Pro Gameplay | 2026\n\n#PS5Pro #Gameplay ')
        self.assertEqual(self.e.caption(self.g), 'Example | PlayStation Gameplay | 1995\n\n#PS1 #Gameplay ')
        self.assertEqual(self.e.caption(dict(self.g,year='')), 'Example | PlayStation Gameplay\n\n#PS1 #Gameplay ')

    def test_status_and_backup(self):
        e = self.e
        original = e.revision
        e.run('publish', self.g)
        self.assertNotEqual(e.revision, original)
        e.state = e.read(e.STATE, {})
        self.assertEqual(e.published(), {e.pair(self.g)})
        with self.assertRaises(ValueError):
            e.run('generate', self.g)
        e.run('undo', self.g)
        self.assertFalse(e.published())
        self.assertEqual(e.read(e.STATE.with_suffix('.backup.json'), {})['games']['0']['state'], 'published')

    def test_draw(self):
        e = self.e
        e.state['prior_channel_matches'] = {'0': {}}
        self.assertFalse(e.published())
        with patch.object(e.threading, 'Thread'):
            e.run('random', {})
        self.assertEqual(e.state['selected'], '1')

    def test_channel_before_trailers(self):
        e=self.e
        e.state['trailers']={'2':dict(video='12345678901',channel='Xbox',confirmed_at=1)}
        e.state['games']['0']=dict(state='published')
        with patch.object(e.threading,'Thread') as thread, patch.object(e.random,'choice',side_effect=lambda pool:pool[-1]):
            e.run('random',{})
            self.assertEqual(e.state['selected'],'1')
            e.busy=False
            e.state['games']['1']=dict(file='ready.mp4')
            e.run('random',{})
            self.assertEqual(e.state['selected'],'2')
            self.assertEqual(thread.call_args.kwargs['args'][0]['credit'],'Xbox')
            e.busy=False
            del e.state['trailers']['2']['confirmed_at']
            with self.assertRaises(ValueError):e.run('random',{})
            e.state['trailers']['2']['confirmed_at']=1
            e.state['games']['2']=dict(state='published')
            with self.assertRaises(ValueError):e.run('random',{})

    def test_delete(self):
        e = self.e
        a, b = [e.CACHE / (v+'.mkv') for v in self.g['videos']]
        a.touch()
        b.touch()
        (e.OUT/'0.mp4').touch()
        e.state['games']['0'] = dict(file='0.mp4',video='sourceB')
        e.run('publish', self.g)
        e.run('delete', self.g)
        e.run('original', self.g)
        self.assertTrue(a.exists())
        self.assertFalse(b.exists())
        self.assertFalse((e.OUT/'0.mp4').exists())
        self.assertIn(e.pair(self.g),e.published())

    def prepare_finish(self):
        e=self.e
        e.state['games']['0']=dict(file='0.mp4',video='sourceB',state='generated')
        for path in (e.CACHE/'sourceA.mkv',e.CACHE/'sourceB.mkv',e.OUT/'0.mp4',e.OUT/'1.mp4'):
            path.touch()
        return dict(id='0',file='0.mp4',revision=e.revision)

    def test_finish(self):
        e=self.e
        data=self.prepare_finish()
        for bad in (dict(data,revision='stale'),dict(data,file='1.mp4')):
            with self.assertRaises(ValueError):e.run('finish',bad)
        with patch.object(e,'write',side_effect=OSError):
            with self.assertRaises(OSError):e.run('finish',data)
        self.assertTrue((e.OUT/'0.mp4').exists())
        self.assertFalse(e.published())
        e.run('finish',data)
        e.state=e.read(e.STATE,{})
        self.assertEqual(e.published(),{e.pair(self.g)})
        self.assertEqual(list(e.CACHE.iterdir()),[e.CACHE/'sourceA.mkv'])
        self.assertEqual(list(e.OUT.iterdir()),[e.OUT/'1.mp4'])
        with self.assertRaises(ValueError):e.run('generate',self.g)

    def test_finish_retry(self):
        e=self.e
        data=self.prepare_finish()
        with patch.object(Path,'unlink',side_effect=PermissionError):
            e.run('finish',data)
        self.assertTrue(e.state['games']['0']['cleanup'])
        e.run('finish',dict(data,revision=e.revision))
        self.assertFalse(e.state['games']['0'].get('cleanup'))
        self.assertFalse((e.OUT/'0.mp4').exists())

    def test_shared_original(self):
        e=self.e
        data=self.prepare_finish()
        e.state['games']['1']=dict(file='1.mp4',video='sourceB')
        with self.assertRaises(ValueError):e.run('finish',data)
        self.assertTrue((e.CACHE/'sourceB.mkv').exists())
        self.assertTrue((e.OUT/'0.mp4').exists())

    def test_names(self):
        e=self.e
        g=dict(self.g,name='50 CENT: BULLETPROOF',platform='PS2')
        self.assertEqual(e.unique_name(g),'50 CENT BULLETPROOF - PS2.mp4')
        (e.OUT/e.unique_name(g)).touch()
        self.assertEqual(e.unique_name(g),'50 CENT BULLETPROOF - PS2 (2).mp4')
        for bad in ('../other.mp4','C:/other.mp4','x:stream.mp4','x.txt'):
            with self.assertRaises(ValueError):e.output_path(bad)
        data=self.prepare_finish()
        name=e.unique_name(self.g)
        (e.OUT/'0.mp4').rename(e.OUT/name)
        e.state['games']['0']['file']=name
        e.run('finish',dict(data,file=name))
        self.assertFalse((e.OUT/name).exists())
        self.assertTrue((e.OUT/'1.mp4').exists())

    def test_gallery(self):
        import threading
        import requests
        import hashlib
        e=self.e
        data=self.prepare_finish()
        target=e.OUT/'0.mp4'
        content=os.urandom(530000)
        target.write_bytes(content)
        with e.ThreadingHTTPServer(('127.0.0.1',0),e.Handler) as server:
            t=threading.Thread(target=server.serve_forever,daemon=True)
            t.start()
            try:
                base='http://127.0.0.1:'+str(server.server_port)
                session=requests.Session()
                session.trust_env=False
                session.headers['Host']='127.0.0.1:8765'
                self.assertEqual(session.get(base+'/sync/list').status_code,403)
                pin=session.post(base+'/gallery-code',json={},headers={'X-Key':e.token}).json()['code']
                auth={'X-Sync-Key':pin}
                key=session.get(base+'/sync/pair',headers=auth).json()['key']
                self.assertEqual(session.get(base+'/sync/pair',headers=auth).status_code,403)
                session.headers['X-Sync-Key']=key
                self.assertEqual(session.get(base+'/list').status_code,403)
                def manifest():return session.get(base+'/sync/list').json()
                items=manifest()['files']
                self.assertEqual(len(items),1)
                url=base+'/sync/file/0/'+items[0]['sha']
                self.assertEqual(session.get(url).content,content)
                self.assertEqual(items[0]['sha'],hashlib.sha256(content).hexdigest())
                target.write_bytes(b'new clip')
                self.assertEqual(session.get(url).status_code,404)
                self.assertNotEqual(items,manifest()['files'])
                e.run('finish',data)
                self.assertEqual(manifest(),dict(files=[],removed=['0']))
                self.assertTrue((e.OUT/'1.mp4').exists())
            finally:
                server.shutdown()
                t.join()
                session.close()

    def test_gallery_missing_file(self):
        e=self.e
        self.prepare_finish()
        (e.OUT/'0.mp4').unlink()
        self.assertEqual(e.gallery.manifest(e.state['games'],e.output_path),dict(files=[],removed=[]))
        e.run('delete',self.g)
        self.assertEqual(e.gallery.manifest(e.state['games'],e.output_path)['removed'],['0'])

    def test_trailer(self):
        import trailers, audit
        e=self.e
        g=e.game('2')
        g['platform']='PS3'
        item=trailers.candidate(g,dict(channel_id=next(iter(trailers.CHANNELS)),title='Example Gameplay Trailer PS3',id='12345678901'))
        self.assertIsNone(trailers.candidate(g,dict(item,id=item['video'],title='Example 2 Trailer PS3')))
        self.assertIsNone(trailers.candidate(g,dict(item,id=item['video'],title='Example Trailer PS5')))
        audit.save(e.HOME/'trailers/2.json',dict(name=g['name'],platform='PS3',items=[item]))
        data=dict(id='2',video=item['video'])
        with self.assertRaises(ValueError):e.run('authorizeTrailer',data)
        e.run('authorizeTrailer',dict(data,confirmed=True))
        self.assertIn('Credit: PlayStation',e.caption(e.details(e.game('2'))))
        e.run('removeTrailer',data)
        self.assertFalse(e.game('2')['videos'])

    def test_audit(self):
        import audit, trailers
        e=self.e
        self.assertEqual(e.details(self.g)['year'],'')
        with patch.object(e,'source') as fetch:
            e.render(self.g,False)
            fetch.assert_not_called()
            self.assertIn('Dados pendentes',e.status)
        self.assertNotIn('1995',e.snapshot()[0]['caption'])
        values,why=audit.decide({'a':dict(year='1995',publisher='EA'),'b':dict(year='1996',publisher='Electronic Arts')})
        self.assertEqual(values['publisher'],'Electronic Arts')
        self.assertEqual(why['year'],'divergente')
        source={'Wikipédia':dict(year='2019',developer='Saber Interactive',publisher='CD Projekt Red')}
        values,why=audit.decide(source)
        self.assertEqual(values,source['Wikipédia'])
        self.assertIn('fonte única',why['year'])
        self.assertEqual(audit.decide(dict(source,other=dict(year='2015')))[0]['year'],'')
        self.assertNotEqual(audit.key('Example II'),audit.key('Example II Remastered'))
        self.assertIsNone(trailers.candidate(self.g,dict(channel_id='fake',title='Example Gameplay Trailer PS1',id='12345678901')))
        self.assertFalse(e.catalog.merge([dict(self.g,platform='Mobile')],[]))

    def test_late_start(self):
        import layout
        e=self.e
        e.state['metadata']={'1':dict(year='1995',publisher='Pub',developer='Studio')}
        source=e.CACHE/'other.mkv'
        subprocess.run([e.FF,'-v','error','-f','lavfi','-i','testsrc2=s=320x180:r=30:d=1',
                        '-f','lavfi','-i','sine=frequency=440:duration=1',
                        '-vf','setpts=PTS+1','-c:v','libx264','-c:a','aac',str(source)],check=True)
        self.assertTrue(e.render(e.game('1'),False),e.status)
        out=e.OUT/'Example - PS2.mp4'
        layout.verify_opening(e.FF,out)
        with self.assertRaisesRegex(ValueError,'quadro 1'):
            layout.verify_opening(e.FF,e.HOME/'render/bg.ppm')

    def test_blank_frame_after_six(self):
        import layout
        valid=bytes(range(256))*18
        with patch.object(layout.subprocess,'check_output',return_value=valid*30+bytes(len(valid))+valid*29):
            with self.assertRaisesRegex(ValueError,'quadro 31'):
                layout.verify_opening('ffmpeg','clip.mp4')

    def test_media(self):
        e = self.e
        e.state['metadata']={'1':dict(year='1995',publisher='Publisher',developer='Studio')}
        for duration in (2, 180):
            path = e.CACHE/'other.mkv'
            subprocess.run([e.FF,'-v','error','-y','-f','lavfi','-i','testsrc2=s=160x90:r=10',
                            '-f','lavfi','-i','sine=frequency=440','-t',str(duration),
                            '-c:v','libx264','-preset','ultrafast','-c:a','aac',str(path)],check=True)
            g = e.game('1')
            if duration==180:
                e.state['games']['1']['start']=0
            e.render(g,duration==180)
            self.assertTrue(e.status.startswith('Short pronto'),e.status)
            out=e.OUT/'Example - PS2.mp4'
            import autotrial
            autotrial.verify_media(e,out)
            self.assertAlmostEqual(e.probe(out),min(150,duration),delta=.2)
            streams=json.loads(subprocess.check_output([e.PROBE,'-v','error','-show_streams','-of','json',str(out)]))['streams']
            self.assertEqual((streams[0]['width'],streams[0]['height'],streams[0]['r_frame_rate']),(1080,1920,'60/1'))
            self.assertEqual(streams[1]['codec_type'],'audio')
            if duration==180:self.assertGreater(e.state['games']['1']['start'],0)
            self.assertEqual(list(e.OUT.iterdir()),[out])


if __name__=='__main__':
    unittest.main()
