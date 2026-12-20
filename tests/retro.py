"""Small libretro host for offline reference runs and Saturn tests."""
import ctypes as c
from contextlib import nullcontext, contextmanager
import os
import struct

ptr, size, string, uint = c.c_void_p, c.c_size_t, c.c_char_p, c.c_uint


class Info(c.Structure):
    _fields_ = [('path', string), ('data', ptr), ('size', size), ('meta', string)]


class Region(c.Structure):
    _fields_ = [('flags', c.c_uint64), ('ptr', ptr), ('offset', size),
                ('start', size), ('select', size), ('disconnect', size),
                ('length', size), ('name', string)]


class MemoryMap(c.Structure):
    _fields_ = [('regions', c.POINTER(Region)), ('count', uint)]


@contextmanager
def session(dll, image, directory, variables, capture=False):
    dll = dll.resolve(strict=True)
    with os.add_dll_directory(str(dll.parent)) if os.name == 'nt' else nullcontext():
        core = c.CDLL(str(dll))
    home = os.fsencode(directory)
    ram = {}
    frame = {'buttons': 0, 'format': 0}
    callbacks = []
    # This core calls the libretro logger unconditionally, including with HLE.
    log = c.CFUNCTYPE(None, c.c_int, string)(lambda level, fmt: None)

    def register(name, ret, *params):
        def attach(f):
            cb = c.CFUNCTYPE(ret, *params)(f)
            callbacks.append(cb)
            getattr(core, 'retro_set_'+name)(cb)
            return f
        return attach

    @register('environment', c.c_bool, uint, ptr)
    def env(cmd, data):
        cmd &= 0xffff
        if cmd == 27:
            c.cast(data, c.POINTER(ptr))[0] = c.cast(log, ptr)
        elif cmd == 36:
            mm = c.cast(data, c.POINTER(MemoryMap)).contents
            for i in range(mm.count):
                r = mm.regions[i]
                if r.ptr and r.length >= 32:
                    ram[r.start] = r.ptr + r.offset
        elif cmd == 15:
            var = c.cast(data, c.POINTER(string))
            if var[0] not in variables:
                return False
            var[1] = variables[var[0]]
        elif cmd in (9, 31):
            c.cast(data, c.POINTER(string))[0] = home
        elif cmd == 10:
            frame['format'] = c.cast(data, c.POINTER(uint))[0]
            return frame['format'] in (0, 1, 2)
        else:
            return False
        return True

    @register('video_refresh', None, ptr, uint, uint, size)
    def video(buf, w, h, pitch):
        if buf and capture:
            frame['pixels'] = c.string_at(buf, h*pitch), w, h, pitch

    @register('audio_sample', None, c.c_int16, c.c_int16)
    def sample(l, r):
        if 'audio' in frame:
            frame['audio'].extend(struct.pack('=hh', l, r))

    @register('audio_sample_batch', size, ptr, size)
    def samples(buf, n):
        if 'audio' in frame:
            frame['audio'].extend(c.string_at(buf, n*4))
        return n
    register('input_poll', None)(lambda: None)
    register('input_state', c.c_int16, uint, uint, uint, uint)(
        lambda port, device, index, key: (frame['buttons'] >> key) & 1 if port == 0 and device == 1 else 0)
    core.retro_init()
    core.retro_load_game.restype = c.c_bool
    info = Info(os.fsencode(image.resolve(strict=True)), None, 0, None)
    if not core.retro_load_game(c.byref(info)):
        core.retro_deinit()
        raise RuntimeError('Core rejected the game')
    try:
        yield core, ram, frame
    finally:
        core.retro_unload_game()
        core.retro_deinit()
