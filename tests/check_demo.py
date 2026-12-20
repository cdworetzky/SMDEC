"""Verify the default example built by python build.py --example."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT/'build'


def check_disc(image):
    # Extract the Mode 1 user data, excluding the raw header and EDC/ECC.
    if len(image) % 2352:
        raise ValueError('Partial raw sector')
    data = b''.join(image[i+16:i+2064] for i in range(0, len(image), 2352))
    if not data.startswith(b'SEGA SEGASATURN '):
        raise ValueError('Missing Saturn boot header')

    def extent(record):
        start = int.from_bytes(record[2:6], 'little')*2048
        size = int.from_bytes(record[10:14], 'little')
        if not size or start+size > len(data):
            raise ValueError('Empty or truncated ISO extent')
        return data[start:start+size]

    pvd = data[16*2048:17*2048]
    if pvd[:7] != b'\x01CD001\x01':
        raise ValueError('Missing ISO 9660 primary volume descriptor')
    directory = extent(pvd[156:190])
    files = {}
    offset = 0
    while offset < len(directory) and directory[offset]:
        record = directory[offset:offset+directory[offset]]
        if not record[25] & 2:
            name = record[33:33+record[32]].decode('ascii').split(';')[0]
            files[name] = extent(record)
        offset += len(record)
    for name, source in [('1ST.BIN', BUILD/'1ST.BIN'), ('MOVIE.BSV', ROOT/'tests/SMDEC.BSV')]:
        if files.get(name) != source.read_bytes():
            raise ValueError(f'Missing or incorrect disc payload: {name}')
        print(f'Verified {name} ({len(files[name])} bytes)')


if __name__ == '__main__':
    if not (BUILD/'libsmdec.a').read_bytes().startswith(b'!<arch>\n'):
        raise ValueError('Invalid SH-2 archive')
    cue = (BUILD/'smdec.cue').read_text(encoding='ascii')
    if 'FILE "smdec.bin" BINARY' not in cue or 'TRACK 01 MODE1/2352' not in cue:
        raise ValueError('Expected a raw Mode 1 track in smdec.cue')
    check_disc((BUILD/'smdec.bin').read_bytes())
