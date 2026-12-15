import contextlib
from pathlib import Path
import tempfile
import drive_stage
import unittest
from unittest.mock import patch
import trial


class TrialTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'clip.mp4'
        self.path.write_bytes(b'0123456789')
        self.receipt = self.path.with_suffix('.json')

    def test_drive_cleanup(self):
        import drive_stage as ds
        import hashlib
        root=self.path.parent
        def fake(method,url,**kwargs):
            if method=='POST' and url==ds.API:
                self.props=kwargs['json']['appProperties']
                return {'id':'copy123'}
            if method=='PATCH':return {'sha256Checksum':self.checksum}
            if method=='GET':return {'appProperties':self.props}
            if method=='POST':self.assertEqual(kwargs['json'],dict(type='anyone',role='reader',allowFileDiscovery=False))
            return {}
        with patch.object(ds,'auth',return_value={}),patch.object(ds,'call',side_effect=fake) as api:
            self.checksum='bad'
            with self.assertRaises(ds.DriveError):
                with ds.stage(root,self.path):self.fail()
            self.assertEqual(api.call_args.args,('DELETE',ds.API+'/copy123'))
            self.checksum=hashlib.sha256(self.path.read_bytes()).hexdigest()
            with self.assertRaisesRegex(RuntimeError,'Meta error'):
                with ds.stage(root,self.path) as url:
                    self.assertIn('id=copy123',url)
                    raise RuntimeError('Meta error')
            self.assertEqual(api.call_args.args,('DELETE',ds.API+'/copy123'))
            self.assertFalse(list(root.glob('pending-*.id')))
            self.assertTrue(self.path.exists())

    def test_drive_only(self):
        import drive_stage
        with patch.object(drive_stage,'stage',return_value=contextlib.nullcontext('https://example.com/drive')), patch.object(trial,'graph') as api:
            api.side_effect=[dict(username=trial.ACCOUNT),dict(id='42'),dict(status_code='FINISHED')]
            result=trial.prepare('token','123',self.path,'caption',self.path.parent,self.receipt)
            self.assertEqual(result['source'],'drive')
            self.assertFalse(result['published'])
            self.assertNotIn('example.com',self.receipt.read_text())

    def test_manual_only(self):
        url='https://temporary.example/secret.mp4'
        with patch.object(drive_stage,'stage',return_value=contextlib.nullcontext(url)), patch.object(trial,'graph') as api:
            api.side_effect=[dict(username='benedictplays'),dict(id='42'),dict(status_code='FINISHED')]
            result=trial.prepare('token','123',self.path,'caption ',None,self.receipt)
            self.assertFalse(result['published'])
            self.assertNotIn(url,self.receipt.read_text())
            self.assertEqual([c.args[1] for c in api.call_args_list],['123','123/media','42'])
            self.assertEqual(api.call_args_list[1].args[2],dict(media_type='REELS',video_url=url,
                caption='caption ',share_to_feed=False,trial_params=dict(graduation_strategy='MANUAL')))

    def test_no_fallback(self):
        with patch.object(drive_stage,'stage',return_value=contextlib.nullcontext('https://example.com/video')), patch.object(trial,'graph') as api:
            api.side_effect=[dict(username='benedictplays'),RuntimeError('rejected')]
            with self.assertRaises(RuntimeError):
                trial.prepare('token','123',self.path,'caption',None,self.receipt)
            self.assertEqual(api.call_count,2)
            self.assertFalse(self.receipt.exists())

    def test_drive_rate_limit(self):
        with patch.object(drive_stage,'stage',side_effect=drive_stage.DriveError('Drive HTTP 429')):
            with self.assertRaises(trial.RateLimited):
                with trial.delivery(self.path,self.path.parent):self.fail()

    def test_missing_authorization(self):
        with self.assertRaises(trial.TransportError):
            with trial.delivery(self.path,self.path.parent):self.fail()
