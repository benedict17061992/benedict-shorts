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

    def test_timetable(self):
        import autotrial as q
        times=['09:00','13:00','18:00','22:00']
        t=q.dt.datetime(2026,12,14,8,45,tzinfo=q.BRT).timestamp()
        self.assertEqual(q.stamp(q.next_slot(times,t,0)),'14/12 09:00')
        self.assertEqual(q.stamp(q.next_slot(times,t,t+900)),'14/12 13:00')
        self.assertEqual(q.stamp(q.next_slot(times,t+14*3600,0)),'15/12 09:00')
        self.assertIsNone(q.next_slot([],t,0))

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
        with patch.object(q.time,'time',return_value=start) as clock, patch.object(e,'render',side_effect=render), patch.object(q,'verify_media'), patch.object(q.trial,'prepare_game',return_value=receipt), patch.object(q.trial,'credentials',return_value=('token','123')), patch.object(q.trial,'graph') as api:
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
        self.assertEqual(self.e.caption(self.g), 'Example - PS1 - 1995\n\n#PS1 #Gameplay ')
        self.assertEqual(self.e.caption(dict(self.g,year='')), 'Example - PS1\n\n#PS1 #Gameplay ')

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

    def test_media(self):
        e = self.e
        e.state['metadata']={'1':dict(year='1995',publisher='Publisher',developer='Studio')}
        for duration in (2, 90):
            path = e.CACHE/'other.mkv'
            subprocess.run([e.FF,'-v','error','-y','-f','lavfi','-i','color=s=160x90:r=10',
                            '-f','lavfi','-i','sine=frequency=440','-t',str(duration),
                            '-c:v','libx264','-preset','ultrafast','-c:a','aac',str(path)],check=True)
            g = e.game('1')
            if duration==90:
                e.state['games']['1']['start']=0
            e.render(g,duration==90)
            self.assertTrue(e.status.startswith('Short pronto'),e.status)
            out=e.OUT/'Example - PS2.mp4'
            self.assertAlmostEqual(e.probe(out),min(65,duration),delta=.2)
            streams=json.loads(subprocess.check_output([e.PROBE,'-v','error','-show_streams','-of','json',str(out)]))['streams']
            self.assertEqual((streams[0]['width'],streams[0]['height'],streams[0]['r_frame_rate']),(1080,1920,'60/1'))
            self.assertEqual(streams[1]['codec_type'],'audio')
            if duration==90:self.assertGreater(e.state['games']['1']['start'],0)
            self.assertEqual(list(e.OUT.iterdir()),[out])


if __name__=='__main__':
    unittest.main()
