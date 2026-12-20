"""Generate MDEC lookup tables and the Saturn SCU DSP inverse transform."""
import math
from pathlib import Path


def dsp():
    # SCU operation fields. M0 = Q16 matrix, M1 = input/result, M2 = temp.
    # M3[0:8] = matrix row starts, M3[8:11] = input, output, block count.
    code = []
    emit = code.append
    def imm(dst, n):
        return 0x1000 | dst << 8 | n
    def move(dst, src):
        return 0x3000 | dst << 8 | src
    def dma(word):
        emit(word)
        emit(0xd3400000 | len(code))  # jump T0 while DMA busy
        emit(0)
    emit(imm(15, 8))
    emit(move(6, 7))
    emit(move(7, 7))
    block = len(code)
    emit(imm(13, 0))
    dma(0xc0010140)
    for src, dst in ((1, 2), (2, 1)):
        emit(imm(12, 0))
        emit(imm(12+src, 0))
        emit(imm(12+dst, 0))
        emit(imm(15, 0))
        emit(imm(10, 7))
        emit(imm(11, len(code)+1))
        # Each matrix row times all eight input rows, transposing on write.
        xy = (1<<25) | (4<<20) | (1<<19) | ((4+src)<<14)
        mac = (6<<26) | (2<<17) | (2<<23)
        for j in range(8):
            emit(xy | (1<<17))           # clear A, fetch X and Y
            emit(xy | (2<<23))           # MUL -> P
            for _ in range(6):
                emit(xy | mac)
            emit(mac | move(12, 3 if j != 7 else 7))
            emit((6<<26) | move(dst, 10))  # ALH -> MCdst
        emit(0xe0000000)
        emit(move(12, 3))                 # BTM delay slot
    emit(imm(13, 0))
    dma(0xc0011140)
    emit(imm(15, 10))
    emit((3<<17) | (3<<14) | imm(5, 1))
    emit((5<<26) | move(3, 9))           # count -= 1
    emit(0xd2080000 | block)             # jump NZ
    emit(0)
    emit(0xf0000000)
    assert len(code) <= 256
    return code


# Run and magnitude in prefix order (MPEG-1 intra AC, PSX BS v2 escapes).
GROUPS = [
    ('11', [1]), ('011', [0x401]), ('010', [2,0x801]),
    ('0011', [0x1001,0xc01]), ('00101', [3]),
    ('00100', [0x3401,6,0x3001,0x2c01,0xc02,0x403,5,0x2801]),
    ('0001', [0x1c01,0x1801,0x402,0x1401]), ('00001', [0x802,0x2401,4,0x2001]),
    ('0000001', [0x4001,0x1402,7,0x803,0x404,0x3c01,0x3801,0x1002]),
    ('00000001', [11,0x2002,0x1003,10,0x804,0x1c02,0x5401,0x5001,
                  9,0x4c01,0x4801,0x405,0xc03,8,0x1802,0x4401]),
    ('000000001', [0x2802,0x2402,0x1403,0xc04,0x805,0x407,0x406,15,
                   14,13,12,0x6801,0x6401,0x6001,0x5c01,0x5801]),
    ('0000000001', list(range(31,15,-1))),
    ('00000000001', list(range(40,31,-1))+list(range(0x40e,0x407,-1))),
    ('000000000001', [0x412,0x411,0x410,0x40f,0x1803,0x4002,0x3c02,0x3802,
                      0x3402,0x3002,0x2c02,0x7c01,0x7801,0x7401,0x7001,0x6c01])
]


def vlc():
    # Primary 9-bit table with a compact extension for rare long codes.
    tab = [0]*512
    extra = {}
    for prefix, values in GROUPS:
        width = len(values).bit_length()-1
        length = len(prefix)+width+1
        for i, value in enumerate(values):
            for sign in range(2):
                code = ((int(prefix, 2)<<width | i)<<1) | sign
                level = (value & 1023)*(-1 if sign else 1)
                symbol = length<<24 | ((value>>10)+1)<<16 | (level & 65535)
                if length <= 9:
                    for k in range(1<<(9-length)):
                        tab[(code<<(9-length))+k] = symbol
                else:
                    high = code>>(length-9)
                    if high not in extra:
                        extra[high] = len(tab)
                        tab[high] = len(tab)
                        tab += [0]*256
                    for k in range(1<<(17-length)):
                        tab[extra[high]+((code<<(17-length))&255)+k] = symbol
    return tab


def assembly_vlc():
    values = []
    for code in vlc():
        if code < 2560:
            values.append(code*4)
        else:
            values.append(((code&65535)<<16) | ((code>>24)*1024) | ((code>>16)&255)*4)
    # Escape, end of block, invalid prefix.
    for j in range(8,16):
        values[j] = 1
    for j in range(256,384):
        values[j] = 2
    return values


ZIG = [0,1,5,6,14,15,27,28,2,4,7,13,16,26,29,42,3,8,12,17,25,30,41,43,
       9,11,18,24,31,40,44,53,10,19,23,32,39,45,52,54,20,22,33,38,46,51,55,60,
       21,34,37,47,50,56,59,61,35,36,48,49,57,58,62,63]
QUANT = [2,16,16,19,16,19,22,22,22,22,22,22,26,24,26,27,
     27,27,26,26,26,26,27,27,27,29,29,29,34,34,34,29,
     29,29,27,27,29,29,32,32,34,34,37,38,37,35,35,34,
     35,38,38,40,40,40,48,48,46,46,56,56,58,69,69,83]


def generate(path):
    def array(name, values, kind='uint32_t'):
        values = list(values)
        lines = [','.join(str(x) for x in values[i:i+8]) for i in range(0,len(values),8)]
        return f'static const {kind} {name}[] = {{\n' + ',\n'.join(lines) + '\n};\n'
    scale = [1]+[math.sqrt(2)*math.cos(i*math.pi/16) for i in range(1,8)]
    weights = []
    for quant in range(1,10):
        for i in range(64):
            k = ZIG.index(i)
            factor = scale[k//8]*scale[k%8]
            weights.append((k<<24) | (QUANT[i]*quant<<12) | round(QUANT[i]*quant*factor*2))
    matrix = [round(65536*(math.cos((2*x+1)*u*math.pi/16)/2 if u else 1/math.sqrt(8)))
              for x in range(8) for u in range(8)]
    target = array('smdec_ac_codes', assembly_vlc()).replace('static const', 'const')
    for name, shift in [('luma',0), ('chroma',12)]:
        target += array(name, [((x>>24)<<18) | ((x>>shift)&4095) for x in weights])
    host = array('vlc',vlc()) + array('weights',weights)
    Path(path).write_text(array('dsp_program',dsp()) + array('matrix',matrix,'int') +
                          '#ifdef __sh__\n' + target + '#else\n' + host + '#endif\n',
                          encoding='ascii')
