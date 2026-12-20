# SMDEC

SMDEC is a Sega Saturn static library for playing PlayStation MDEC BS v2 movies with stereo XA audio. Both SH-2s decode alternating columns, the SCU DSP transforms chroma, and the 68000 and SCSP DSP handle audio and timing. No game assets, expansion cartridge or MPEG card are required.

The player reads **BSV2** streams. [Pack a raw STR file](#prepare-movies) before playback, or start with the included [16-second Atlantis launch](tests/SMDEC.BSV). SMDEC displays the center **320 × 192** pixels of a **320 × 240, 15 fps** source on a 320 × 224 NTSC screen. It crops 24 source lines from each edge and adds 16 black lines above and below the picture.

## Build and play

On Windows, install **Python 3.9 or newer** and **Git**. From the project root, run the following command in PowerShell.

```powershell
python build.py --example
```

The first build uses Git to fetch the Windows compiler and common SDK files from a [pinned Jo Engine revision](https://github.com/johannes-fetz/joengine/tree/556d081146211b6a1cfa6591d70f9487d406758b). It caches them under `build/` for offline rebuilds. SMDEC includes its own [68000 assembler](tools/m68k.py). Both the library and demo build with the Python standard library.

| Command | Output |
| --- | --- |
| `python build.py` | SH-2 static library at `build/libsmdec.a` |
| `python build.py --example` | Library and bootable demo at `build/smdec.cue` and `build/smdec.bin` |

To use an existing Windows Jo Engine SDK without downloading anything, pass `--sdk C:\path\to\joengine` or set `SMDEC_SDK` to the directory containing `Compiler`. The library uses SH-2 GCC, binutils and SGL 3.02J headers. The demo also needs `Compiler/COMMON/IP.BIN` and the SGL libraries.

Open `build/smdec.cue` in a Saturn emulator with `smdec.bin` in the same directory. The [demo](example/main.c) plays once, then blanks the screen and halts. Playback has been verified in emulation. Physical Saturn timing remains unverified.

The demo uses video and audio from NASA Kennedy's [STS-135 Space Shuttle Launch](https://commons.wikimedia.org/wiki/File:STS-135_Space_Shuttle_Launch.ogv), marked public domain in the United States. SMDEC uses a cropped edit with the original launch commentary. See [NASA's media guidelines](https://www.nasa.gov/nasa-brand-center/images-and-media/).

## Use in a Saturn program

Reserve the [hardware and RAM](#hardware-ownership) before playback. Add `include/` to your compiler's include path and include [smdec.h](include/smdec.h). Link the application objects first, then `libsmdec.a`, then your GFS dependencies if using the file adapter. The example uses `SEGA_SYS.A` and `LIBCD.A` and supplies traps for unused DMA hooks. An application with its own DMA support should retain its existing hooks.

```c
#include "smdec.h"

/* After initializing GFS and making MOVIE.BSV available in its directory. */
smdec_result play_clip(void) {
    return smdec_play_file("MOVIE.BSV", 240, 0, 0);
}
```

The `240` argument is the exact frame count of the included movie. For another movie, use the count reported by the importer. Both playback functions block on the master SH-2. They return `SMDEC_OK` after the final audio interval, `SMDEC_SKIPPED` on a callback request, or a specific error from the header.

The final two arguments are an optional callback and a user pointer. At each presentation the master calls `callback(user, frame, ticks)` with the zero-based picture number and elapsed 44.1 kHz sample count. Return nonzero to skip. Keep callbacks short and avoid recursive playback or competing hardware access.

For other storage, pass a [smdec_source](include/smdec.h) to `smdec_play`. Supply the exact unpadded byte count and a sequential reader starting at byte zero. It receives requests of up to 128 KiB, with a shorter final request. Return 1 when all requested bytes are available, 0 for a pending transfer, or a negative value on failure. Async readers must supply both poll and cancel functions. Cancel must stop all writes before returning. SMDEC holds at most one request open. The caller owns the source and its lifetime. Only the GFS adapter opens and closes files.

## Prepare movies

Run the following after the first build so the output directory exists. The packer requires a new output file. The example builder counts the packets automatically and replaces the demo CUE/BIN. Run `python build.py --example` again to restore the included movie.

```powershell
python -m tools.pack input.str build/MOVIE.BSV
python build.py --example build/MOVIE.BSV
```

The [importer](tools/pack.py) takes one raw STR file with 2,352-byte sectors, a single video sequence and at most one stereo 37.8 kHz 4-bit XA stream. Video must use the standard BS v2 tables, 320 × 240, quantizers 1–9 and 4-byte-aligned frame lengths. BS v3 and other dimensions are unsupported. Playback assumes 15 fps. The importer trims excess audio and pads missing audio with silence.

The packed file concatenates 1–32,767 packets with no sector padding between frames. Each packet occupies 5,508–21,000 bytes. Budget for sustained drive throughput as well as peaks. A valid packet size alone does not guarantee real-time playback.

| Byte offset | Contents |
| --- | --- |
| 0 | ASCII `BSV2` |
| 4, 8, 12 | Big-endian 32-bit picture number, total packet size and quantizer |
| 16–95 | Twenty big-endian bit offsets from the first coded block to the second macroblock in each column |
| 96–2795 | 90 XA records of two predictor bytes and 28 stereo nibble pairs |
| 2796 onward | Original little-endian BS v2 payload including its eight-byte header |

The importer walks the variable-length codes to validate runs and locate columns. It preserves the compressed video bytes. The on-console decoder uses fixed-point transforms, a quantized color lookup and RGB555 output, so reconstructed pixels can differ from a PlayStation decode.

## Hardware ownership

Stop competing tasks before playback. Run with the BIOS slave startup vector available, the application BSS cleared, and the master stack outside the reserved regions. See the [example entry point](example/start.S) and [linker guard](example/saturn.ld).

| Resource | During playback |
| --- | --- |
| Master SH-2 | Even columns, input streaming, audio pages, callback and VBlank presentation |
| Second SH-2 | Odd columns, independent bit reader and luma transforms |
| SCU DSP | 26 chroma IDCTs per column, 520 per picture. Both CPUs submit jobs and overlap them with luma work |
| 68000 and SCSP DSP | XA unpacking, prediction, interpolation and a 2,940-sample clock per picture |
| Low work RAM `[0x00250000, 0x002D6000)` | 512 KiB byte ring and room for the largest wrapped packet |
| High work RAM `[0x060E0000, 0x060F0000)` | Two private column workspaces, uncached mailbox and descending worker stack |
| VDP1 and VDP2 | VDP1 VRAM holds the color table. VDP2 uses three RGB555 cell pages and their maps |
| Sound system | Exclusive use of sound RAM, mixer slots, sound CPU and DSP program |

After video startup, cleanup blanks VDP2, stops the worker and SCU DSP, restores the previous worker entry address, and shuts down movie audio. Reinitialize graphics, sound and any previous slave task before resuming your program. SMDEC does not preserve VRAM contents, sound banks or the previous processor programs.

Only the example reserves a four-word report at `0x00200000`. It records the signature `0x534D4443`, playback status, number of frames presented and most recent sample count. Status is 0 during playback, 1 on completion, 2 on skip, or one plus the library error code. Values 100–106 indicate example initialization or DMA errors.
