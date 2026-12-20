"""Compare the player's SCSP program to the independent host XA decoder."""
from array import array
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from tools.pack import audio
from tests.reference import decode_xa, movie_fir_reference


@unittest.skipUnless(shutil.which('gcc'), 'host GCC needed')
class MovieDSP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.exe = Path(tmp.name, 'xa_dsp.exe')
        subprocess.run(['gcc', '-std=c11', '-O2', '-Wall', '-Werror',
                        Path(__file__).with_name('xa_dsp.c'), '-o', cls.exe], check=True)

    def check_stream(self, data, expected_pcm):
        count = len(data)//30 * 28
        self.assertGreater(count, 0)
        actual = subprocess.run([self.exe], input=data, stdout=subprocess.PIPE,
                                check=True).stdout
        left, right = expected_pcm
        expected = array('h', [0]) * (2*count)
        expected[::2] = array('h', left)
        expected[1::2] = array('h', right)
        self.assertEqual(len(actual), 4*count)
        if actual != expected.tobytes():
            for i, (a, b) in enumerate(zip(memoryview(actual).cast('h'), expected)):
                if a != b:
                    self.fail(f'XA pair {i//2} channel {i%2} got {a}, expected {b}')

    def test_predictors_and_ring_wrap(self):
        # All legal shifts, both signs, saturation and a continuous history
        # through a complete 32K-word ring revolution.
        sectors = []
        headers = [16*f+s for f in range(4) for s in range(13)]
        for k in range(15):
            raw = bytearray(2352)
            raw[16:20] = b'\x01\x01\x64\x01'
            for i in range(18):
                start = 24+128*i
                h = bytes(headers[(18*k+i+j) % len(headers)] for j in range(8))
                raw[start:start+16] = h[:4]*2 + h[4:]*2
                raw[start+16:start+128] = bytes((j*37+i) & 255 for j in range(112))
            sectors.append(raw)
        data = b''.join(record for sector in sectors for record in audio(sector))
        count = len(sectors)*2016
        expected_pcm = decode_xa(sectors, 1, count)
        self.check_stream(data, expected_pcm)
        # Recompute the windowed sinc independently of the MPRO tables.
        # Exercise every phase, including holds that fall on unit seams.
        import numpy as np
        result = subprocess.run([self.exe, '--fir'], input=data, stdout=subprocess.PIPE,
                                check=True).stdout
        samples = np.frombuffer(result, dtype='=i2').reshape(-1, 2)
        self.assertEqual(len(samples), count*7//6)
        for ch, pcm in enumerate(expected_pcm):
            ref = movie_fir_reference(pcm).clip(-32768, 32767)
            self.assertLessEqual(int(np.max(abs(samples[:, ch]-ref))), 1)
