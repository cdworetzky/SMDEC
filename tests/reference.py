"""Independent audio reference and conversion of the fixture back to STR."""
import struct

from tools.test_movie import FRAMES, write_str


def reconstruct(movie, path):
    """Recover raw sectors from the checked-in fixture without downloading the source."""
    data = movie.read_bytes()
    frames, records = [], []
    pos = 0
    while pos < len(data):
        magic, index, size, q = struct.unpack_from('>4sIII', data, pos)
        assert magic == b'BSV2' and index == len(frames) and 5508 <= size <= 21000
        records.extend(data[i:i+30] for i in range(pos+96, pos+2796, 30))
        frames.append(data[pos+2796:pos+size])
        pos += size
    assert len(frames) == FRAMES and pos == len(data)
    write_str(path, frames, records)


def decode_xa(sectors, channel, frames):
    """Stereo 37.8 kHz, four-bit XA. Preserve both predictors across sectors."""
    samples = [[], []]
    filters = ((0, 0), (60, 0), (115, -52), (98, -55))
    for raw in sectors:
        if raw[17] != channel or not raw[18] & 4:
            continue
        if raw[16] != 1 or raw[18] & 127 != 0x64 or raw[19] != 1:
            raise ValueError('Unexpected XA coding')
        for group in range(24, 24+2304, 128):
            for unit in range(8):
                header = raw[group+4+unit]
                shift = header & 15
                if header >= 0x40 or shift > 12:
                    raise ValueError('Invalid XA predictor')
                a, b = filters[header >> 4]
                side = unit & 1
                pcm = samples[side]
                last = pcm[-1] if pcm else 0
                older = pcm[-2] if pcm else 0
                for k in range(group+16+unit//2, group+128, 4):
                    bits = raw[k] >> (4*side)
                    delta = ((bits & 7)-(bits & 8))*4096 >> shift
                    value = delta + ((a*last+b*older+32) >> 6)
                    older, last = last, max(-32768, min(32767, value))
                    pcm.append(last)
        if len(samples[0]) >= frames:
            return samples
    raise ValueError(f'Short XA clip channel {channel}')


def movie_fir_reference(pcm):
    """Seven phases of eight-tap Lanczos interpolation in source time.

    Recompute coefficients without using the SCSP tap order or tables.
    The four output ticks of delay make the filter causal.
    """
    import numpy as np
    x=np.asarray(pcm,dtype=np.int32)
    if len(x)%6:
        raise ValueError('Incomplete XA phase group')
    groups=len(x)//6
    padded=np.pad(x,(7,0))
    output=np.zeros((groups,7),dtype=np.int32)
    for n in range(7):
        t=(n-4)*6/7
        indices=int(np.floor(t))+4-np.arange(8)
        coeff=np.sinc(indices-t)*np.sinc((indices-t)/4)
        weights=np.rint(coeff*3648/coeff.sum()).astype(np.int32)
        weights[coeff.argmax()]+=3648-weights.sum()
        for index,weight in zip(indices,weights):
            output[:,n]+=padded[index+7::6][:groups]*weight
    return output.ravel()>>12
