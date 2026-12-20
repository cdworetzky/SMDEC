"""Encode a 16-second NASA Kennedy STS-135 excerpt for SMDEC tests."""
import argparse
import hashlib
import math
import os
from pathlib import Path
import struct
import subprocess

import numpy as np
from PIL import Image

from .mdec_tables import GROUPS, QUANT, ZIG
from .pack import pack

FRAMES = 240
ROOT = Path(__file__).resolve().parents[1]
SOURCE_SHA256 = 'ace1a790cf46893ed3977cb6d8fb73d7b023a6d2d6616b496f6f24d1aa7a22b0'


def excerpt(ffmpeg, source):
    """Keep the launch audio continuous. Cut to the onboard view at 13.6 s."""
    if hashlib.sha256(source.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise ValueError('Expected NASA Kennedy STS-135 OGV from the README')

    def extract(*args):
        return subprocess.check_output([ffmpeg, '-v', 'error', '-i', source, *args, 'pipe:1'])

    shots = []
    for start, count, crop in [(8, 204, '1200:720'), (34.6, 36, '940:564')]:
        raw = extract('-ss', str(start), '-frames:v', str(count), '-an', '-vf',
                      f'fps=15,crop={crop},scale=320:192:flags=lanczos,format=rgb24',
                      '-f', 'rawvideo')
        shots.append(np.frombuffer(raw, dtype=np.uint8).reshape(count, 192, 320, 3))
    # Leave headroom for ringing in the SH-2 fixed-point color lookup.
    rgb = np.concatenate(shots).clip(14, 239)
    raw = extract('-ss', '8', '-t', '16', '-vn', '-ar', '37800', '-ac', '2', '-f', 's16le')
    pcm = np.frombuffer(raw, dtype='<i2').reshape(-1, 2)
    if abs(len(pcm)-FRAMES*2520) > 100:
        raise ValueError('Unexpected audio duration')
    samples = np.zeros((FRAMES*2520, 2), dtype=np.float64)
    samples[:len(pcm)] = pcm[:len(samples)]
    fade = np.linspace(0, 1, 1890)[:, None]
    samples[:len(fade)] *= fade
    samples[-len(fade):] *= fade[::-1]
    return rgb, np.rint(samples*(27500/np.abs(samples).max())).astype(np.int32)


def codes():
    result = {}
    for prefix, values in GROUPS:
        width = len(values).bit_length()-1
        for i, value in enumerate(values):
            for sign in (0, 1):
                key = value >> 10, (value & 1023)*(-1 if sign else 1)
                result[key] = prefix + (format(i, f'0{width}b') if width else '') + str(sign)
    return result


AC = codes()
DCT = np.cos(np.pi*np.outer(np.arange(8), 2*np.arange(8)+1)/16)/2
DCT[0] = 1/math.sqrt(8)


def encode(im, q=4):
    y, cb, cr = (np.asarray(p, dtype=float)-128 for p in im.convert('YCbCr').split())
    def sub(p):
        return p.reshape(15, 8, 2, 20, 8, 2).mean((2, 5)).transpose(2, 0, 1, 3)
    luma = y.reshape(15, 2, 8, 20, 2, 8).transpose(3, 0, 1, 4, 2, 5)
    blocks = np.stack([sub(cr), sub(cb), *[luma[:, :, i, j] for i in range(2)
                                          for j in range(2)]], axis=2).reshape(-1, 8, 8)
    freq = (DCT @ blocks @ DCT.T).reshape(-1, 64)[:, np.argsort(ZIG)]
    levels = np.rint(freq*8/(np.array(QUANT)*q)).astype(int)
    levels[:, 0] = np.rint(freq[:, 0]/2).clip(-512, 511)
    bits = []
    ac = 0
    for block in levels:
        bits.append(f'{block[0] & 1023:010b}')
        previous = 0
        for k in np.flatnonzero(block[1:])+1:
            run, level = int(k-previous-1), int(block[k])
            code = AC.get((run, level))
            if code is None:
                assert -512 <= level <= 511
                code = f'000001{run:06b}{level & 1023:010b}'
            bits.append(code)
            previous = k
            ac += 1
        bits.append('10')
    stream = ''.join(bits)+'0111111111'
    stream += '0'*(-len(stream) % 32)
    words = [int(stream[i:i+16], 2) for i in range(0, len(stream), 16)]
    return struct.pack('<4H', (3600+ac+63)//64*32, 0x3800, q, 2) + struct.pack(f'<{len(words)}H', *words)


def soundtrack(pcm):
    """Encode stereo XA units. Choose a predictor and scale independently
    per channel, then feed the quantized samples back into the predictor."""
    filters = [(0, 0), (60, 0), (115, -52), (98, -55)]
    previous = np.vstack((np.zeros((2, 2), dtype=np.int32), pcm))
    errors = np.stack([pcm-((a*previous[1:-1]+b*previous[:-2]+32) >> 6)
                       for a, b in filters]).reshape(4, -1, 28, 2)
    peaks = np.max(np.abs(errors), axis=2)
    choice = peaks.argmin(axis=0)
    step = np.ceil(np.log2(np.maximum(1, peaks.min(axis=0)/7))).clip(0, 12).astype(int)
    headers = (choice*16+12-step).astype(np.uint8)
    codes = np.empty_like(pcm, dtype=np.uint8)
    for side in range(2):
        last = older = 0
        packed = bytearray()
        source = pcm[:, side].tolist()
        for i, h in enumerate(headers[:, side].tolist()):
            a, b = filters[h >> 4]
            shift = 12-(h & 15)
            rounding = (1 << shift)//2
            for value in source[28*i:28*i+28]:
                pred = (a*last+b*older+32) >> 6
                code = max(-8, min(7, (value-pred+rounding) >> shift))
                packed.append(code & 15)
                older, last = last, max(-32768, min(32767, pred+(code << shift)))
        codes[:, side] = np.frombuffer(packed, dtype=np.uint8)
    stereo = (codes[:, 0] | (codes[:, 1] << 4)).reshape(-1, 28)
    return [bytes(h)+bytes(c) for h, c in zip(headers, stereo)]


def xa_sectors(records):
    for start in range(0, len(records), 72):
        data = bytearray()
        for i in range(start, start+72, 4):
            units = records[i:i+4]
            params = b''.join(r[:2] for r in units)
            data.extend(params[:4]*2+params[4:]*2)
            data.extend(bytes(112))
            for j, record in enumerate(units):
                data[-112+j::4] = record[2:]
        yield bytes(data)


def pictures(rgb):
    for i, pixels in enumerate(rgb):
        im = Image.new('RGB', (320, 240))
        im.paste(Image.fromarray(pixels), (0, 24))
        # At most eight video sectors when two XA sectors share the slot.
        for q in range(2, 10):
            bs = encode(im, q)
            if len(bs) <= 8*2016:
                yield bs
                break
        else:
            raise ValueError(f'Frame {i} exceeds the stream budget')


def sector(i, submode, data):
    m, rem = divmod(i+150, 4500)
    s, f = divmod(rem, 75)
    msf = bytes((v//10)*16+v % 10 for v in (m, s, f))
    subheader = bytes((1, 1, submode, int(submode == 0x64)))
    # Raw STR fixture for the importer, no optical-disc EDC/ECC.
    return b'\0'+b'\xff'*10+b'\0'+msf+b'\2'+subheader*2+data.ljust(2328, b'\0')


def write_str(path, video, records):
    xa = xa_sectors(records)
    with path.open('wb') as f:
        for n, bs in enumerate(video):
            parts = (len(bs)+2015)//2016
            assert parts <= 8
            chunk = 0
            for i in range(n*10, n*10+10):
                if i % 8 == 0:
                    raw = sector(i, 0x64, next(xa))
                elif chunk < parts:
                    header = struct.pack('<IHHIIHH', 0x80010160, chunk, parts, n+1, len(bs), 320, 240)
                    raw = sector(i, 0x48, header+bs[:8]+bytes(4)+bs[2016*chunk:2016*(chunk+1)])
                    chunk += 1
                else:
                    raw = sector(i, 0, b'')
                f.write(raw)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--ffmpeg', default=os.environ.get('FFMPEG', 'ffmpeg'))
    args = parser.parse_args()
    build = ROOT/'build'
    build.mkdir(exist_ok=True)
    rgb, pcm = excerpt(args.ffmpeg, args.source)
    write_str(build/'test.str', pictures(rgb), soundtrack(pcm))
    out = build/'test.bsv'
    out.unlink(missing_ok=True)
    count = pack(build/'test.str', out)
    print(f'{out}  {count} frames  {out.stat().st_size} bytes')
