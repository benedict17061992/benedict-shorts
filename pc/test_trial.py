import contextlib
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import requests
import trial


class TrialTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'clip.mp4'
        self.path.write_bytes(b'0123456789')
        self.receipt = self.path.with_suffix('.json')

    def test_route(self):
        handler = trial.handler_for(self.path,'/secret.mp4')
        with trial.ThreadingHTTPServer(('127.0.0.1',0),handler) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                base = f'http://127.0.0.1:{server.server_port}'
                for suffix in ('/','/clip.mp4','/panel.key','/secret.mp4/extra'):
                    self.assertEqual(requests.get(base+suffix,timeout=3).status_code,404)
                url=base+'/secret.mp4'
                self.assertEqual(requests.head(url,timeout=3).headers['Content-Length'],'10')
                r=requests.get(url,headers={'Range':'bytes=3-6'},timeout=3)
                self.assertEqual((r.status_code,r.content),(206,b'3456'))
                self.assertEqual(requests.get(url,timeout=3).content,self.path.read_bytes())
            finally:
                server.shutdown()

    def test_manual_only(self):
        url='https://temporary.example/secret.mp4'
        with patch.object(trial,'temporary_url',return_value=contextlib.nullcontext(url)), patch.object(trial,'graph') as api:
            api.side_effect=[dict(username='benedictplays'),dict(id='42'),dict(status_code='FINISHED')]
            result=trial.prepare('token','123',self.path,'caption ',None,self.receipt)
            self.assertFalse(result['published'])
            self.assertNotIn(url,self.receipt.read_text())
            self.assertEqual([c.args[1] for c in api.call_args_list],['123','123/media','42'])
            self.assertEqual(api.call_args_list[1].args[2],dict(media_type='REELS',video_url=url,
                caption='caption ',share_to_feed=False,trial_params=dict(graduation_strategy='MANUAL')))

    def test_no_fallback(self):
        with patch.object(trial,'temporary_url',return_value=contextlib.nullcontext('https://example.com/video')), patch.object(trial,'graph') as api:
            api.side_effect=[dict(username='benedictplays'),RuntimeError('rejected')]
            with self.assertRaises(RuntimeError):
                trial.prepare('token','123',self.path,'caption',None,self.receipt)
            self.assertEqual(api.call_count,2)
            self.assertFalse(self.receipt.exists())


    def test_shared_tunnel_revocation(self):
        from unittest.mock import Mock
        tunnel=trial.SharedTunnel()
        with trial.ThreadingHTTPServer(('127.0.0.1',0),trial.handler_for(None,None)) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            tunnel.server=server
            server.active=None
            tunnel.proc=Mock()
            tunnel.proc.poll.return_value=None
            tunnel.url=tunnel.local=f'http://127.0.0.1:{server.server_port}'
            try:
                with tunnel.serve(self.path,None) as first:
                    self.assertEqual(server.transfer,dict(probe='ok',requests=0,bytes=0))
                    self.assertEqual(requests.get(first,timeout=3).content,self.path.read_bytes())
                    self.assertEqual(server.transfer['requests'],1)
                self.assertIsNone(server.transfer)
                self.assertEqual(requests.get(first,timeout=3).status_code,404)
                with tunnel.serve(self.path,None) as second:
                    self.assertNotEqual(first,second)
                    self.assertEqual(requests.get(first,timeout=3).status_code,404)
                    self.assertEqual(requests.get(second,timeout=3).status_code,200)
                self.assertEqual(requests.get(second,timeout=3).status_code,404)
            finally:server.shutdown()
