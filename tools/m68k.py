"""Small Motorola 68000 assembler for src/movie_feed.s.

Only the driver's instruction and addressing modes are supported. All
instruction widths are explicit, so forward branches need just one fixup.
"""
import math
from pathlib import Path
import re
import struct


def number(expr, symbols):
    """Constants, absolute symbols and sums of products in the memory map."""
    def atom(text):
        if text.startswith('$'):
            return int(text[1:], 16)
        if text.isdecimal():
            return int(text)
        if text not in symbols:
            raise ValueError(f'unknown symbol {text}')
        return symbols[text]

    return sum(math.prod(atom(x) for x in term.split('*')) for term in expr.split('+'))


def register(name, kind):
    if not re.fullmatch(kind + '[0-7]', name):
        raise ValueError(f'expected {kind} register, got {name}')
    return int(name[1])


def address(text, symbols, long=False):
    """Return mode/register bits followed by any extension words."""
    if re.fullmatch('[da][0-7]', text):
        return (8 if text[0] == 'a' else 0) + int(text[1]), []
    if m := re.fullmatch(r'\(a([0-7])\)(\+?)', text):
        return (24 if m[2] else 16) + int(m[1]), []
    if m := re.fullmatch(r'(\d+)\(a([0-7])\)', text):
        return 40 + int(m[2]), [int(m[1])]
    if m := re.fullmatch(r'0\(a([0-7]),d([0-7])\.w\)', text):
        return 48 + int(m[1]), [int(m[2]) << 12]
    if text.endswith('.w'):
        return 56, [number(text[:-2], symbols)]
    immediate = text.startswith('#')
    value = number(text.removeprefix('#'), symbols)
    if immediate and not long:
        return 60, [value]
    return (60 if immediate else 57), [value >> 16, value & 65535]


BRANCH = {'bra': 0, 'bsr': 1, 'bhi': 2, 'bhs': 4, 'blo': 5, 'bne': 6, 'beq': 7, 'bmi': 11}
IMMEDIATE = {'andi.w': 0x0240, 'subi.w': 0x0440, 'addi.w': 0x0640, 'cmpi.w': 0x0c40}
BINARY = {'add.w': 0xd040, 'sub.w': 0x9040, 'or.w': 0x8040, 'cmp.w': 0xb040,
          'adda.w': 0xd0c0, 'cmpa.l': 0xb1c0, 'lea': 0x41c0}


def instruction(op, args, symbols):
    if op == 'rts' and not args:
        return [0x4e75]
    # A comma inside a brief indexed address is part of the operand.
    src, dst = re.split(r',(?![^()]*\))', args)
    if op in ('moveq', 'lsl.w', 'addq.w'):
        if not src.startswith('#'):
            raise ValueError('expected immediate')
        value = number(src[1:], symbols)
        reg = register(dst, 'd')
        if op == 'moveq':
            if not -128 <= value <= 127:
                raise ValueError('moveq immediate out of range')
            return [0x7000 | reg << 9 | (value & 255)]
        if not 1 <= value <= 8:
            raise ValueError('quick count out of range')
        return [(0xe148 if op == 'lsl.w' else 0x5040) | (value & 7) << 9 | reg]

    mode, extra = address(src, symbols, long=op == 'cmpa.l')
    if op == 'move.w' and dst == 'sr':
        return [0x46c0 | mode, *extra]
    if op in ('move.w', 'move.b'):
        target, tail = address(dst, symbols)
        if target == 60 or 8 <= target < 16:
            raise ValueError('invalid move destination')
        base = 0x3000 if op == 'move.w' else 0x1000
        return [base | (target & 7) << 9 | (target >> 3) << 6 | mode, *extra, *tail]
    if op in IMMEDIATE and mode == 60:
        return [IMMEDIATE[op] | register(dst, 'd'), *extra]
    if op in BINARY:
        kind = 'a' if op in ('lea', 'adda.w', 'cmpa.l') else 'd'
        return [BINARY[op] | register(dst, kind) << 9 | mode, *extra]
    raise ValueError(f'unsupported instruction {op}')


def assemble_file(path):
    symbols, fixups = {}, []
    data = bytearray()
    origin = None
    for line_no, line in enumerate(Path(path).read_text(encoding='ascii').splitlines(), 1):
        line = line.partition(';')[0].strip()
        if not line:
            continue
        try:
            if m := re.fullmatch(r'(\w+)\s+equ\s+(.+)', line):
                symbols[m[1]] = number(m[2], symbols)
                continue
            if line.startswith('org '):
                if origin is not None:
                    raise ValueError('multiple origins')
                origin = number(line.split()[1], symbols)
                continue
            if origin is None:
                raise ValueError('missing org')
            if ':' in line:
                name, line = line.split(':', 1)
                if name in symbols:
                    raise ValueError(f'duplicate label {name}')
                symbols[name] = origin + len(data)
                line = line.strip()
                if not line:
                    continue
            op, *rest = line.split()
            args = ''.join(rest)
            short = op.endswith('.s')
            branch = op.removesuffix('.s')
            if branch in BRANCH or op == 'dbra':
                if op == 'dbra':
                    reg, args = args.split(',')
                    opcode = 0x51c8 | register(reg, 'd')
                else:
                    opcode = 0x6000 | BRANCH[branch] << 8
                fixups.append((len(data)+2, short, args, line_no))
                words = [opcode] if short else [opcode, 0]
            else:
                words = instruction(op, args, symbols)
            data.extend(struct.pack(f'>{len(words)}H', *words))
        except (ValueError, struct.error) as exc:
            raise ValueError(f'{path}:{line_no}: {exc}') from exc

    for pc, short, label, line_no in fixups:
        if label not in symbols:
            raise ValueError(f'{path}:{line_no}: unknown label {label}')
        delta = symbols[label] - (origin + pc)
        if short and (not delta or not -128 <= delta <= 127):
            raise ValueError(f'{path}:{line_no}: invalid short branch to {label}')
        struct.pack_into('>b' if short else '>h', data, pc-int(short), delta)
    return bytes(data), symbols, origin
