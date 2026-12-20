"""Build the SH-2 static library and, optionally, the GFS example disc."""
import argparse
import importlib.util
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

from tools import m68k
from tools.mdec_tables import generate

ROOT = Path(__file__).resolve().parent
BUILD = ROOT/'build'
SRC = ROOT/'src'
SDK_REPO = 'https://github.com/johannes-fetz/joengine.git'
SDK_REV = '556d081146211b6a1cfa6591d70f9487d406758b'


def sdk_root(override):
    """Cache only the pinned Windows compiler and common SDK files."""
    if override:
        return Path(override).resolve()
    sdk = BUILD/('joengine-' + SDK_REV[:12])
    if sdk.is_dir():
        return sdk
    print(f'Fetching Jo Engine compiler {SDK_REV} from {SDK_REPO}', flush=True)
    BUILD.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=BUILD) as tmp:
        def git(*args):
            subprocess.run(['git', *args], cwd=tmp, check=True)

        try:
            git('init', '--quiet')
            git('fetch', '--depth=1', '--no-tags', SDK_REPO, SDK_REV)
            git('-c', 'core.autocrlf=false', 'checkout', SDK_REV, '--',
                'Compiler/WINDOWS', 'Compiler/COMMON', 'LICENSE')
        except (OSError, subprocess.CalledProcessError) as exc:
            raise SystemExit('SDK download failed. Check Git and network access or supply '
                             f'--sdk PATH to an existing Jo Engine installation.\n{exc}') from exc
        # Publish the cache only when checkout has completed successfully.
        files = Path(tmp)/'sdk'
        files.mkdir()
        for name in ('Compiler', 'LICENSE'):
            (Path(tmp)/name).rename(files/name)
        files.rename(sdk)
    return sdk


def feed(assembler):
    asm = m68k
    if assembler:
        spec = importlib.util.spec_from_file_location('m68k', assembler)
        asm = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(asm)
    binary, symbols, _ = asm.assemble_file(str(SRC/'movie_feed.s'))
    if symbols['start'] != 0x400 or len(binary) > 0xc00 or len(binary) % 2:
        raise ValueError('68000 movie driver exceeds allocation or is misaligned')
    (BUILD/'feed.bin').write_bytes(binary)
    (BUILD/'feed.S').write_text('''.section .rodata
.balign 4
.global _smdec_feed_image
.global _smdec_feed_end
_smdec_feed_image:
.incbin "feed.bin"
_smdec_feed_end:
''', encoding='ascii')


def count_frames(data):
    pos = count = 0
    while pos < len(data):
        magic, n, length, q = struct.unpack_from('>4sIII', data, pos)
        if (magic != b'BSV2' or n != count or not 5508 <= length <= 21000
                or length % 4 or not 1 <= q <= 9):
            raise ValueError(f'Invalid packet at {pos}')
        pos += length
        count += 1
    if pos != len(data) or not 1 <= count <= 32767:
        raise ValueError('Invalid stream length')
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk', type=Path, default=os.getenv('SMDEC_SDK'),
                        help='existing Jo Engine SDK root, bypassing the first-build Git download')
    parser.add_argument('--assembler', type=Path, default=os.getenv('SMDEC_M68K'),
                        help='optional Python assembler in place of the bundled 68000 assembler')
    parser.add_argument('--example', nargs='?', type=Path, const=ROOT/'tests/SMDEC.BSV',
                        help='build a CUE/BIN using the test movie or the specified BSV file')
    parser.add_argument('--skip-at', type=int, default=-1, help='example callback skip frame')
    args = parser.parse_args()
    compiler = sdk_root(args.sdk)/'Compiler'
    tools = compiler/'WINDOWS'
    sgl = compiler/'COMMON/SGL_302j'
    required = [tools/'bin/sh-elf-gcc.exe', tools/'sh-elf/bin/ar.exe', sgl/'INC/SEGA_GFS.H']
    if args.example:
        required += [tools/'bin/sh-elf-objcopy.exe', compiler/'COMMON/IP.BIN',
                     sgl/'LIB_ELF/SEGA_SYS.A', sgl/'LIB_ELF/LIBCD.A']
    for path in required:
        if not path.is_file():
            parser.error(f'Missing {path}. Point --sdk at the directory containing Compiler.')
    env = dict(os.environ)
    env['PATH'] = os.pathsep.join([str(tools/'bin'), str(tools/'Other Utilities'), env['PATH']])

    def run(exe, *params):
        subprocess.run([tools/exe, *params], check=True, cwd=BUILD, env=env)

    def gcc(*params):
        run('bin/sh-elf-gcc.exe', '-m2', '-std=gnu99', '-ffreestanding', '-fno-builtin',
            '-fno-strict-aliasing', '-Wall', '-I.', '-I', ROOT/'include', '-I', sgl/'INC', *params)

    BUILD.mkdir(exist_ok=True)
    generate(BUILD/'mdec_tables.h')
    feed(args.assembler)
    units = [SRC/name for name in ('mdec.c', 'player.c', 'mdec_worker.S', 'movie_audio.c', 'gfs.c')]
    units.append(BUILD/'feed.S')
    for unit in units:
        gcc('-O3' if unit.name == 'mdec.c' else '-Os', '-c', unit, '-o', unit.stem+'.o')
    run('sh-elf/bin/ar.exe', 'rcs', 'libsmdec.a', *(u.stem+'.o' for u in units))
    print('Built', BUILD/'libsmdec.a')
    if args.example:
        from example.disc import iso_sectors, raw_sector
        example = ROOT/'example'
        libs = sgl/'LIB_ELF'
        movie = args.example.read_bytes()
        frames = count_frames(movie)
        gcc('-Os', '-nostartfiles', '-Wl,-Map,example.map', '-T', example/'saturn.ld',
            f'-DMOVIE_FRAMES={frames}', f'-DSKIP_AT={args.skip_at}',
            example/'start.S', example/'main.c', 'libsmdec.a',
            libs/'SEGA_SYS.A', libs/'LIBCD.A', '-o', 'example.elf')
        run('bin/sh-elf-objcopy.exe', '-O', 'binary', 'example.elf', '1ST.BIN')
        files = {'1ST.BIN': (BUILD/'1ST.BIN').read_bytes(), 'MOVIE.BSV': movie}
        ip = (compiler/'COMMON/IP.BIN').read_bytes()
        with (BUILD/'smdec.bin').open('wb') as f:
            for i, data in enumerate(iso_sectors(ip, files)):
                f.write(raw_sector(i, data))
        (BUILD/'smdec.cue').write_text('FILE "smdec.bin" BINARY\n  TRACK 01 MODE1/2352\n'
                                      '    INDEX 01 00:00:00\n', encoding='ascii')
        print('Built', BUILD/'smdec.cue', f'({frames} frames)')


if __name__ == '__main__':
    sys.dont_write_bytecode = True
    main()
