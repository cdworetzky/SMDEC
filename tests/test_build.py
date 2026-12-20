"""Check the sound driver and offline toolchain selection without an SDK."""
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build
from tools.m68k import assemble_file


class StandaloneBuild(unittest.TestCase):
    def test_sound_driver(self):
        # Match the image used by the original emulator-verified demo.
        binary, symbols, origin = assemble_file(build.SRC/'movie_feed.s')
        self.assertEqual((origin, symbols['start'], len(binary)), (0x400, 0x400, 324))
        self.assertEqual(hashlib.sha256(binary).hexdigest(),
                         '85d26d9c2f2691f9a5ed24742248eee62489fd82bbb1511b8367985623827c5e')

    def test_branch_fixups(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp)/'loop.s'
            source.write_text('org $400\nstart: bsr done\nbra.s start\ndone: rts\n', encoding='ascii')
            self.assertEqual(assemble_file(source)[0], bytes.fromhex('6100 0004 60fa 4e75'))
            source.write_text('org $400\nbra.s missing\n', encoding='ascii')
            with self.assertRaisesRegex(ValueError, 'unknown label'):
                assemble_file(source)

    def test_offline_sdk(self):
        with TemporaryDirectory() as tmp, patch.object(build, 'BUILD', Path(tmp)), \
                patch('build.subprocess.run') as run:
            cache = Path(tmp)/('joengine-' + build.SDK_REV[:12])
            cache.mkdir()
            external = Path(tmp)/'custom'
            self.assertEqual(build.sdk_root(None), cache)
            self.assertEqual(build.sdk_root(external), external.resolve())
            run.assert_not_called()
