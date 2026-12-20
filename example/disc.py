"""Minimal single-track Saturn disc for the SMDEC example."""
import re
import struct

BLOCK = 2048
SYNC = b'\0' + b'\xff'*10 + b'\0'
STAMP = bytes([100, 1, 1, 0, 0, 0, 0])


def pair(i, width=4):
    return i.to_bytes(width, 'little') + i.to_bytes(width, 'big')


def entry(name, lba, size, directory=False):
    row = bytearray(33 + len(name) + (len(name) % 2 == 0))
    row[0] = len(row)
    row[2:10] = pair(lba)
    row[10:18] = pair(size)
    row[18:25] = STAMP
    row[25] = 2 if directory else 0
    row[28:32] = pair(1, 2)
    row[32:33+len(name)] = bytes([len(name)]) + name
    return bytes(row)


def iso_sectors(ip, files):
    """IP area, volume descriptors, path tables, root extent, then contiguous files."""
    if ip[:16] != b'SEGA SEGASATURN ' or not 256 <= len(ip) <= 32768:
        raise ValueError('Invalid Saturn IP template')
    if min(files) != '1ST.BIN' or not 0 < len(files['1ST.BIN']) <= 0xDC000:
        raise ValueError('Missing or oversized Saturn loader')
    header = bytearray(ip.ljust(32768, b'\0'))
    header[16:32] = b'SMDEC'.ljust(16)
    header[32:48] = b'T-SM0001  V0.001'
    header[48:64] = b'20000101CD-1/1  '
    header[64:96] = b'U'.ljust(16) + b'JW'.ljust(16)
    label = b'SMDEC PLAYER'
    header[96:208] = label.ljust(112)
    struct.pack_into('>II', header, 0xf0, 0x06004000, 0)
    directory = entry(b'\0', 20, BLOCK, True)
    root = directory + entry(b'\1', 20, BLOCK, True)
    count = 21
    for name, data in sorted(files.items()):
        if not re.fullmatch(r'[A-Z0-9_]{1,8}\.[A-Z0-9_]{1,3}', name):
            raise ValueError(f'Expected ISO 8.3 name, got {name}')
        root += entry((name+';1').encode(), count, len(data))
        count += (len(data) + BLOCK - 1) // BLOCK
    count += 150
    if len(root) > BLOCK or count > 333000:
        raise ValueError('Disc layout exceeds root or CD capacity')
    pvd = bytearray(BLOCK)
    pvd[:7] = b'\x01CD001\x01'
    pvd[8:72] = b'SEGA SATURN'.ljust(32) + b'SMDEC'.ljust(32)
    pvd[80:88] = pair(count)
    pvd[120:132] = pair(1, 2)*2 + pair(BLOCK, 2)
    pvd[132:140] = pair(10)
    struct.pack_into('<I', pvd, 140, 18)
    struct.pack_into('>I', pvd, 148, 19)
    pvd[156:190] = directory
    pvd[190:813] = b' ' * 623
    pvd[813:881] = (b'2000010100000000\0' * 2 + (b'0'*16 + b'\0') * 2)
    pvd[881] = 1
    for i in range(0, len(header), BLOCK):
        yield bytes(header[i:i+BLOCK])
    yield bytes(pvd)
    yield b'\xffCD001\x01'.ljust(BLOCK, b'\0')
    for order in '<>':
        yield struct.pack(order+'BBIHB', 1, 0, 20, 1, 0).ljust(BLOCK, b'\0')
    yield root.ljust(BLOCK, b'\0')
    for _, data in sorted(files.items()):
        for i in range(0, len(data), BLOCK):
            yield data[i:i+BLOCK].ljust(BLOCK, b'\0')
    for _ in range(150):
        yield bytes(BLOCK)


def tables():
    edc, mul, div = [], [], [0]*256
    for i in range(256):
        v = i
        for _ in range(8):
            v = (v >> 1) ^ (0xd8018001 if v & 1 else 0)
        edc.append(v)
        t = (i << 1) ^ (0x11d if i & 128 else 0)
        mul.append(t)
        div[t ^ i] = i
    return edc, mul, div


EDC, MUL, DIV = tables()


def ecc_indices(rows, cols, scale, stride):
    return [[12 + ((r//2 * scale + r%2 + c*stride) % (rows*cols))
             for c in range(cols)] for r in range(rows)]


P = ecc_indices(86, 24, 2, 86)
Q = ecc_indices(52, 43, 86, 88)


def raw_sector(lba, data):
    minutes, rest = divmod(lba + 150, 4500)
    seconds, frames = divmod(rest, 75)
    msf = bytes((v//10)*16 + v%10 for v in (minutes, seconds, frames))
    sector = bytearray(SYNC + msf + b'\1' + data)
    crc = 0
    for v in sector:
        crc = (crc >> 8) ^ EDC[(crc ^ v) & 255]
    sector.extend(struct.pack('<I8x', crc))
    for matrix in (P, Q):
        ecc = bytearray(2*len(matrix))
        for row, indices in enumerate(matrix):
            a = b = 0
            for i in indices:
                v = sector[i]
                a = MUL[a ^ v]
                b ^= v
            ecc[row] = a = DIV[MUL[a] ^ b]
            ecc[row + len(matrix)] = a ^ b
        sector.extend(ecc)
    return sector
