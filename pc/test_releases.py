import unittest
from unittest.mock import patch,Mock
from types import SimpleNamespace
import threading
import releases
import autotrial as a


class Releases(unittest.TestCase):
    def test_twice_daily_brasilia(self):
        for hour in (0,12):
            dt=a.dt.datetime(2026,12,20,hour,tzinfo=a.BRT).timestamp()
            self.assertNotEqual(releases.period(dt-1),releases.period(dt))
            self.assertEqual(releases.period(dt),releases.period(dt+43199))

    def test_first_scan_and_variants(self):
        db={}
        p='PS5 Pro'
        items=[('aaaaaaaaaaa','Example | 30 FPS'),(releases.PILOT,'Stranger Than Heaven | PS5 Pro Gameplay')]
        releases.integrate(db,p,items,[],{})
        db['scans'][p]=0
        items+= [('bbbbbbbbbbb','Example | 60 FPS'),('ccccccccccc','Example: DLC | PS5 Pro')]
        for _ in range(2):releases.integrate(db,p,items,[],{})
        games=db['games']
        self.assertEqual(len({g['id'] for g in games.values()}),4)
        self.assertEqual(sum(bool(g.get('priority')) for g in games.values()),2)
        self.assertTrue(games['bbbbbbbbbbb']['variant'])
        self.assertNotIn('priority',games['aaaaaaaaaaa'])
        self.assertEqual(games['aaaaaaaaaaa']['tag'],'PS5Pro')

    def test_new_base_ps5_upload_stays_in_regular_draw(self):
        db={'scans':{'PS5':1}}
        releases.integrate(db,'PS5',[('aaaaaaaaaaa','Example | PS5 Gameplay')],[],{})
        self.assertNotIn('priority',db['games']['aaaaaaaaaaa'])

    def test_preserve_published_id(self):
        rows=[('aaaaaaaaaaa','A | PS5'),('bbbbbbbbbbb','A | PS5')]
        old=releases.catalog.parse([v+' | PS5 Gameplays | '+t for v,t in rows])
        db={}
        releases.integrate(db,'PS5',rows,old,{old[0]['id']:{'video':'bbbbbbbbbbb'}})
        self.assertEqual(db['games']['bbbbbbbbbbb']['id'],old[0]['id'])
        self.assertTrue(db['games']['aaaaaaaaaaa']['variant'])

    def test_verify_and_uncertain_do_not_change_schedule(self):
        e=SimpleNamespace(lock=threading.RLock(),busy=False,log=Mock(),write=Mock(),STATE='s',
                          state={'games':{'x':{}}},game=lambda gid:dict(platform='PS5 Pro'),
                          pair=lambda g:('PS5 Pro','game'),config={'trials':{'times':['22:00'],'temporary_link':True}})
        q=object.__new__(a.Queue)
        q.e=e
        q.save=Mock()
        normal=dict(gid='original',slot=9999999999)
        x=dict(extra=True,phase='verify',gid='x',label='Extra',media='123',attempt=1234,slot=1234)
        q.data=dict(job=normal,extra=x,last=111,stock=[{'gid':'stock'}])
        with patch.object(a.trial,'graph',return_value=dict(username=a.trial.ACCOUNT,is_shared_to_feed=False,permalink='test')):
            q.verify(x,'test')
        self.assertEqual(q.data['last'],111)
        self.assertIs(q.data['job'],normal)
        self.assertNotIn('extra',q.data)
        q.data['extra']=dict(x,phase='sending')
        with patch.object(a.trial,'graph') as graph:
            q.priority()
            graph.assert_not_called()
        self.assertTrue(q.data['backup']['x']['extra'])
        self.assertEqual(q.data['stock'],[{'gid':'stock'}])
