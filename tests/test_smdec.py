"""Host regressions for the importer, ring, transforms and DSP programs."""
from pathlib import Path
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest

from tools import mdec_tables
from tools.pack import packet, pack
from tools.test_movie import FRAMES
from tests.reference import reconstruct

ROOT = Path(__file__).resolve().parents[1]


def flat(dc):
    # Absolute DC, EOB for every block. No alignment at column boundaries.
    bits = (('0'*10 + '10')*2 + (format(dc & 1023, '010b')+'10')*4)*300
    bits += '0111111111' + '0'*22
    words = [int(bits[i:i+16], 2) for i in range(0, len(bits), 16)]
    return struct.pack('<4H', 1824, 0x3800, 1, 2) + struct.pack(f'<{len(words)}H', *words)


class Movie(unittest.TestCase):
    def test_lossless_packet(self):
        bs = flat(-512)
        xa = bytes(range(90))*30
        data = packet(12, bs, xa)
        self.assertEqual(struct.unpack_from('>4sIII', data), (b'BSV2', 12, len(data), 1))
        self.assertEqual(struct.unpack_from('>20I', data, 16), tuple(72+1080*i for i in range(20)))
        self.assertEqual(data[96:2796], xa)
        self.assertEqual(data[2796:], bs)
        with self.assertRaises(ValueError):
            packet(12, bs, xa[:-1])
        with self.assertRaises(ValueError):
            packet(12, bs[:-4]+bytes(4), xa)

    def test_invalid_stream(self):
        bs = bytearray(flat(0))
        for offset, value in ((0, 0), (3, 0), (4, 10), (6, 3)):
            bad = bs.copy()
            bad[offset] = value
            with self.assertRaises(ValueError):
                packet(0, bad, bytes(2700))
        # Escape with a run of 63 puts the first AC outside an 8x8 block.
        bits = '0'*10 + '000001' + '111111' + '0000000001'
        struct.pack_into('<HH', bs, 8, int(bits[:16], 2), int(bits[16:], 2))
        with self.assertRaisesRegex(ValueError, 'AC run exceeds'):
            packet(0, bs, bytes(2700))

    def test_hardware_limits(self):
        code = mdec_tables.dsp()
        self.assertLessEqual(len(code), 256)
        self.assertEqual(code[-1], 0xf0000000)
        self.assertEqual([word & 255 for word in code if word>>28 == 12], [64, 64])
        for code, packed in zip(mdec_tables.vlc(), mdec_tables.assembly_vlc()):
            if code >= 2560:
                self.assertEqual(packed >> 16, code & 65535)
                self.assertEqual((packed >> 10) & 63, code >> 24)
                self.assertEqual((packed & 255)//4, (code >> 16) & 255)

    @unittest.skipUnless(shutil.which('gcc'), 'host GCC needed')
    def test_stream(self):
        with TemporaryDirectory() as tmp:
            program = Path(tmp)/'stream.exe'
            subprocess.run(['gcc', '-std=c11', '-O2', '-Wall', '-Werror', '-I', ROOT/'include',
                            ROOT/'tests/stream.c', '-o', program], check=True)
            subprocess.run([program, ROOT/"tests/SMDEC.BSV"], check=True, timeout=5)

    @unittest.skipUnless(shutil.which('gcc'), 'host GCC needed')
    def test_flat_frames(self):
        with TemporaryDirectory() as tmp:
            mdec_tables.generate(Path(tmp)/'mdec_tables.h')
            lib = Path(tmp)/'mdec.dll'
            subprocess.run(['gcc', '-std=c11', '-O2', '-shared', '-fPIC', '-I', tmp,
                            ROOT/'src/mdec.c', '-o', lib], check=True)
            # Keep the DLL lifetime inside the temporary directory on Windows.
            import sys
            subprocess.run([sys.executable, '-c', '''
import ctypes as c, sys
decode=c.CDLL(sys.argv[1]).smdec_reference
decode.argtypes=[c.c_void_p, c.c_char_p, c.c_int]
out=(c.c_uint32*(256*192))()
for color in (0x80008000,0xc210c210,0xffffffff):
    packet=sys.stdin.buffer.read(5508)
    assert len(packet)==5508 and decode(out,packet,10)
    for y in range(192):
        assert all(x==color for x in out[256*y:256*y+160])
        assert not any(out[256*y+160:256*y+256])
''', lib], input=b''.join(packet(i, flat(dc), bytes(2700))
                           for i,dc in enumerate((-512,0,511))), check=True)

    def test_str_roundtrip(self):
        with TemporaryDirectory() as tmp:
            raw = Path(tmp)/'test.str'
            out = Path(tmp)/'test.bsv'
            reconstruct(ROOT/"tests/SMDEC.BSV", raw)
            self.assertEqual(pack(raw, out), FRAMES)
            self.assertEqual(out.read_bytes(), (ROOT/'tests/SMDEC.BSV').read_bytes())
            with self.assertRaises(FileExistsError):
                pack(raw, out)
            raw.write_bytes(raw.read_bytes()[:-1])
            with self.assertRaises(ValueError):
                pack(raw, Path(tmp)/'invalid.bsv')
