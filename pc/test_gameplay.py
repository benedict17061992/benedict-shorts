import unittest
from unittest.mock import patch
import gameplay as g

ACTIVE=(.8,.7,False,False,False)
BLANK=(0,1,True,True,False)
MENU=(0,.9,True,False,False)


class GameplayTests(unittest.TestCase):
    def test_loading_and_menu(self):
        for pause in (BLANK,MENU):
            data=[ACTIVE]*330+[pause]*12+[ACTIVE]*330
            options=list(g.ranked(data,0,336,None))
            self.assertFalse(g.score(data[170:469])[0])
            for _ in range(8):
                t=g.choose(options)
                self.assertTrue(t+g.CLIP<=165.5 or t>=171)

    def test_audio_and_opening(self):
        silent=(.8,0,False,False,True)
        self.assertGreater(g.score([ACTIVE]*129),g.score([silent]*129))
        self.assertGreater(g.score([ACTIVE]*124+[MENU]*5),g.score([MENU]*5+[ACTIVE]*124))
        self.assertFalse(g.score([BLANK]+[ACTIVE]*128)[0])

    def test_top_three_distinct(self):
        with patch.object(g.random,'choice',side_effect=lambda items:items[-1]) as pick:
            result=g.choose([(True,90,0),(True,89,1),(True,88,22),(True,87,40),
                             (True,86,60),(False,99,85)])
            self.assertEqual(result,40)
            self.assertEqual(len(pick.call_args.args[0]),3)
        self.assertEqual(g.choose([(True,90,1),(True,50,40)]),1)

    def test_alternate_and_short(self):
        self.assertEqual(g.best_start(None,None,g.CLIP-1),0)
        options=list(g.ranked([ACTIVE]*419,0,210,12))
        self.assertTrue(options)
        self.assertTrue(all(abs(t-12)>=min(15,(210-g.CLIP)/3) for _,_,t in options))
        with patch.object(g,'read',side_effect=TimeoutError):
            self.assertIsNone(g.best_start(None,None,210))

    def test_audio_variation_and_no_audio(self):
        import array
        samples=array.array('h',[200]*2000+[6000]*2000).tobytes()
        frames=bytes([0,90]*2592)+bytes([10,100]*2592)
        active=next(g.features(frames,samples))
        steady=next(g.features(frames,array.array('h',[6000]*4000).tobytes()))
        self.assertGreater(active[1],steady[1])
        self.assertGreater(next(g.features(frames,b''))[0],0)

    def test_samples_stay_in_video(self):
        for duration in (66,450,451,600,36000):
            blocks=g.samples(duration)
            self.assertLessEqual(sum(length for _,length in blocks),450)
            for start,length in blocks:
                self.assertGreaterEqual(start,0)
                self.assertLessEqual(start+length,duration)

    def test_second_pass_only_when_needed(self):
        blocks=[(120,210),(650,210)]
        with patch.object(g,'samples',return_value=blocks),patch.object(g,'read',return_value=b''),patch.object(g,'features',side_effect=[[BLANK]*419,[MENU]*419,[ACTIVE]*419]) as scan:
            t=g.best_start(None,None,1000)
            self.assertEqual(scan.call_count,3)
            self.assertTrue(t<120 or 330<=t<650 or t>=860)
