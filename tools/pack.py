"""Repackage raw 2352-byte STR sectors as a Saturn BSV2 stream."""
import argparse
from pathlib import Path
import struct

from .mdec_tables import vlc

AUDIO_BYTES = 2700
VLC = vlc()
WORDS = tuple(f'{i:016b}' for i in range(65536))


def packet(n, bs, xa):
    """Index all 20 columns, preserving the complete little-endian BS v2 frame."""
    if len(xa) != AUDIO_BYTES or len(bs) % 4 or not 2712 <= len(bs) <= 18204:
        raise ValueError(f'Invalid packet length at frame {n}')
    words, magic, q, version = struct.unpack_from('<4H', bs)
    if magic != 0x3800 or version != 2 or not 1 <= q <= 9:
        raise ValueError(f'Frame {n} requires BS v2 with quantizer 1..9')
    bits = ''.join(map(WORDS.__getitem__, struct.unpack_from(f'<{len(bs)//2-4}H', bs, 8)))
    end = len(bits)
    bits += '0'*32
    offsets = []
    pos = ac = 0
    for i in range(1800):
        if i % 90 == 6:  # first macroblock intersecting source lines 24..215
            offsets.append(pos)
        pos += 10
        k = 0
        while bits[pos:pos+2] != '10':
            if pos >= end:
                raise ValueError(f'Truncated frame {n}')
            code = int(bits[pos:pos+17], 2)
            symbol = VLC[code >> 8]
            if 0 < symbol < 2560:
                symbol = VLC[symbol + (code & 255)]
            if symbol:
                k += (symbol >> 16) & 255
                pos += symbol >> 24
            elif code >> 11 == 1:
                k += 1 + ((code >> 5) & 63)
                pos += 22
            else:
                raise ValueError(f'Bad VLC at frame {n} bit {pos}')
            if k >= 64:
                raise ValueError(f'AC run exceeds block {i} in frame {n}')
            ac += 1
        pos += 2
    if bits[pos:pos+10] != '0111111111' or (3600+ac+63)//64*32 != words:
        raise ValueError(f'Bad terminator or expanded count at frame {n}')
    return struct.pack('>4sIII20I', b'BSV2', n, len(bs)+2796, q, *offsets) + xa + bs


def sectors(path):
    with path.open('rb') as f:
        while raw := f.read(2352):
            if len(raw) != 2352 or raw[16:20] != raw[20:24]:
                raise ValueError('Expected complete 2352-byte sectors with duplicate XA subheaders')
            yield raw


def audio(raw):
    if raw[18] & 127 != 0x64 or raw[19] != 1:
        raise ValueError('Expected 37.8 kHz stereo 4-bit XA')
    for offset in range(24, 2328, 128):
        g = raw[offset:offset+128]
        if g[:4] != g[4:8] or g[8:12] != g[12:16]:
            raise ValueError('XA parameter copies differ')
        for i in range(4):
            headers = g[4+2*i:6+2*i]
            if any(h >= 64 or (h & 15) > 12 for h in headers):
                raise ValueError('Bad XA predictor')
            yield headers + g[16+i::4]


def pictures(path):
    data = bytearray()
    frame = None
    chunk = 0
    for lba, s in enumerate(sectors(path)):
        if s[18] & 4 or not s[18] & 0x7f:
            continue
        tag, part, parts, number, size, w, h = struct.unpack_from('<IHHIIHH', s, 24)
        if frame is None:
            frame = number
        if (tag, part, number, w, h) != (0x80010160, chunk, frame, 320, 240):
            raise ValueError(f'Unexpected STR header at sector {lba}')
        if chunk == 0:
            header = s[30:52]
        if s[30:52] != header or not 0 < size <= min(parts*2016, 18204) or size % 4:
            raise ValueError(f'Inconsistent STR header at sector {lba}')
        data.extend(s[56:2072])
        chunk += 1
        if chunk == parts:
            if data[:8] != s[44:52]:
                raise ValueError(f'BS header mismatch at sector {lba}')
            yield data[:size]
            data.clear()
            frame += 1
            chunk = 0
    if chunk or frame is None:
        raise ValueError('Empty or truncated STR')


def pack(path, output):
    # Audio and video can end in different sectors. Trim excess or pad with
    # filter-zero silent records. Never combine multiple XA channels.
    xa = bytearray()
    channel = None
    for raw in sectors(path):
        if raw[18] & 4:
            if channel is not None and channel != raw[16:18]:
                raise ValueError('Multiple XA streams')
            channel = raw[16:18]
            xa.extend(b''.join(audio(raw)))
    frames = 0
    with output.open('xb') as f:
        try:
            for n, bs in enumerate(pictures(path)):
                if n >= 32767:
                    raise ValueError('Movie exceeds 32767 frames')
                page = xa[n*AUDIO_BYTES:(n+1)*AUDIO_BYTES]
                f.write(packet(n, bs, page.ljust(AUDIO_BYTES, b'\0')))
                frames += 1
        except BaseException:
            f.close()
            output.unlink()
            raise
    return frames


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    count = pack(args.source, args.output)
    print(f'{count} frames, {args.output.stat().st_size} bytes, {count/15:.2f} s')
