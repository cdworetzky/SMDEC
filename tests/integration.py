"""Boot build/smdec.cue with a Yabause libretro core exposing low work RAM."""
import argparse
import os
import sys
import ctypes
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.retro import session
from tests.reference import decode_xa, movie_fir_reference, reconstruct
from tools.pack import sectors
from tools.test_movie import FRAMES


def capture(frame):
    raw, w, h, pitch = frame['pixels']
    encoding = ('BGR;15', 'BGRX', 'BGR;16')[frame['format']]
    assert (w, h) == (320, 224)
    return np.asarray(Image.frombytes('RGB', (w, h), raw, 'raw', encoding, pitch))


def reference_video(exe, path):
    raw = subprocess.check_output([exe, '-v', 'error', '-f', 'psxstr', '-i', path,
                                   '-an', '-vf', 'crop=320:192:0:24', '-pix_fmt', 'rgb24',
                                   '-f', 'rawvideo', 'pipe:1'])
    return np.frombuffer(raw, dtype=np.uint8).reshape(FRAMES, 192, 320, 3)


def check_picture(rgb, n, reference):
    # Match the actual scanout against the corresponding FFmpeg frame.
    # Check every SH-2 column and reject stale or early frames even if
    # the immediately adjacent shots look very similar.
    actual = rgb[16:208].astype(np.int16)
    delta = actual-reference[n]
    columns = np.abs(delta).reshape(192, 20, 16, 3).mean(axis=(0, 2, 3))
    assert columns.max() < 7, (n, columns)
    for neighbor in (n-1, n+1):
        if 0 <= neighbor < FRAMES:
            assert columns.mean() < np.abs(actual-reference[neighbor]).mean(), (n, neighbor)
    psnr = 10*np.log10(255**2/np.square(delta.astype(float)).mean())
    assert psnr > 30, (n, psnr)
    return psnr


def check_audio(captured, start, path):
    stereo = decode_xa(sectors(path), 1, FRAMES*2520)
    expected = np.stack([movie_fir_reference(ch).clip(-32768, 32767) >> 2
                         for ch in stereo], axis=1)
    # One common offset for both channels across the entire recording.
    # Align on the initial countdown using the first 4096 stereo pairs.
    def distance(offset):
        return np.abs(captured[offset:offset+4096]-expected[:4096]).sum()
    begin = min(range(start-735, start+736), key=distance)
    pcm = captured[begin:begin+len(expected)]
    assert pcm.shape == expected.shape == (FRAMES*2940, 2)
    difference = np.abs(pcm-expected)
    assert difference.max() <= 2, (difference.max(), np.unravel_index(difference.argmax(), difference.shape))
    return pcm


def preview(exe, pictures, pcm, directory):
    audio = directory/'audio.pcm'
    audio.write_bytes(pcm.tobytes())
    out = ROOT/'build/SMDEC.mp4'
    subprocess.run([exe, '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                    '-s', '320x224', '-r', '15', '-i', '-', '-f', 's16le', '-ar', '44100',
                    '-ac', '2', '-i', audio, '-vf', 'scale=960:672:flags=neighbor',
                    '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-crf', '14', '-c:a', 'aac',
                    '-metadata', 'title=SMDEC | STS-135 Space Shuttle Launch',
                    '-metadata', 'comment=Footage and audio by NASA Kennedy. Edited for SMDEC.',
                    '-movflags', '+faststart', str(out)],
                   input=b''.join(pic.tobytes() for pic in pictures), check=True)
    print(out)


def verify(args, directory):
    options = {b'yabause_force_hle_bios': b'enabled', b'yabause_frameskip': b'disabled'}
    image = ROOT/'build/smdec.cue'
    raw = directory/'reference.str'
    reconstruct(ROOT/'tests/SMDEC.BSV', raw)
    reference = reference_video(args.ffmpeg or os.environ.get('FFMPEG', 'ffmpeg'), raw)
    pictures, errors, psnr = [], [], []
    shown = 0
    with session(args.core, image, directory, options, capture=True) as (core, ram, frame):
        if 0x200000 not in ram:
            raise RuntimeError('The core must expose low work RAM at 0x00200000 via libretro')
        frame['audio'] = bytearray()
        for tick in range(1500):
            core.retro_run()
            buf = bytearray(ctypes.string_at(ram[0x200000], 16))
            buf[::2], buf[1::2] = buf[1::2], buf[::2]
            magic, state, count, clock = struct.unpack('>4I', buf)
            if magic != 0x534d4443:
                continue
            if state:
                break
            if count != shown:
                assert count == shown+1, (shown, count)
                shown, changed = count, tick
                errors.append(clock-(count-1)*2940)
                if count == 1:
                    start = len(frame['audio'])//4-735
            # The new VDP2 page takes effect on the next scanout.
            if shown and tick == changed+2:
                rgb = capture(frame)
                psnr.append(check_picture(rgb, shown-1, reference))
                pictures.append(rgb)
        else:
            raise RuntimeError(f'Playback timeout after {shown} pictures')
        if args.skip_at is not None:
            assert (state, count) == (2, args.skip_at+1), (state, count)
            print(f'Skipped at frame {count-1}')
            return
        assert (state, count, len(pictures)) == (1, FRAMES, FRAMES), (state, count, len(pictures))
        assert max(map(abs, errors)) <= 735, (min(errors), max(errors))
        pcm = check_audio(np.frombuffer(frame['audio'], dtype='<i2').reshape(-1, 2), start, raw)
        print(f'{FRAMES} pictures verified, minimum PSNR {min(psnr):.2f} dB, '
              f'clock error {min(errors)}..{max(errors)} samples, {len(pcm)} stereo pairs verified')
        if args.ffmpeg:
            preview(args.ffmpeg, pictures, pcm, directory)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--core', type=Path, default=os.getenv('SMDEC_CORE'),
                        required=not os.getenv('SMDEC_CORE'),
                        help='Yabause libretro core exposing low work RAM (or set SMDEC_CORE)')
    parser.add_argument('--skip-at', type=int)
    parser.add_argument('--ffmpeg', help='also export an MP4 of verified emulator output')
    with TemporaryDirectory() as tmp:
        verify(parser.parse_args(), Path(tmp))
