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

    def test_text(self):
        self.assertEqual(self.e.caption(self.g), 'Example - PS1 - 1995\n\n#PS1 #Gameplay')
        self.assertEqual(self.e.caption(dict(self.g,year='')), 'Example - PS1\n\n#PS1 #Gameplay')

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

    def test_media(self):
        e = self.e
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
            out=e.OUT/'1.mp4'
            self.assertAlmostEqual(e.probe(out),min(65,duration),delta=.2)
            streams=json.loads(subprocess.check_output([e.PROBE,'-v','error','-show_streams','-of','json',str(out)]))['streams']
            self.assertEqual((streams[0]['width'],streams[0]['height'],streams[0]['r_frame_rate']),(1080,1920,'60/1'))
            self.assertEqual(streams[1]['codec_type'],'audio')
            if duration==90:self.assertGreater(e.state['games']['1']['start'],0)
            self.assertEqual(list(e.OUT.iterdir()),[out])


if __name__=='__main__':
    unittest.main()
