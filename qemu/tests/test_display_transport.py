#!/usr/bin/env python3
"""Display capture cadence and scanout gating, without a live VM."""

from pathlib import Path
import struct
import sys
import unittest
import zlib
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'ui'))
import server


class DisplayTransport(unittest.TestCase):
    def test_shared_scanout(self):
        board = server.Board()
        board.state['power'] = True
        board.mirror = bytearray(4 + 2 * server.SLOT)
        self.assertIsNone(board.capture())
        struct.pack_into('=I', board.mirror, 4 + server.SLOT, 0x00ab1234)
        struct.pack_into('=I', board.mirror, 0, 1)
        frame = board.capture()
        self.assertEqual(frame[:8], b'\x89PNG\r\n\x1a\n')
        self.assertEqual(zlib.decompress(frame[41:])[:4], b'\0\xab\x12\x34')
        struct.pack_into('=I', board.mirror, 4, 0x00ab1234)
        struct.pack_into('=I', board.mirror, 0, 2)
        self.assertIs(board.capture(), frame)
        struct.pack_into('=I', board.mirror, 0, 0)
        self.assertIsNone(board.capture())

    @patch.object(server, 'qmp_command')
    @patch.object(server, 'time')
    def test_capture_cadence(self, clock, command):
        board = server.Board()
        board.monitor = object()
        board.state['power'] = True
        board.image = Mock()
        board.image.read_bytes.side_effect = [b'first', b'second']
        command.side_effect = [{}, True, {}, True, {}, False]
        for tick, expected in enumerate((b'first', b'second', None)):
            clock.monotonic.return_value = 1 + tick / 60
            self.assertEqual(board.capture(), expected)
            clock.monotonic.return_value += 0.008
            self.assertEqual(board.capture(), expected)
            self.assertEqual(command.call_count, 2 * (tick + 1))
        command.assert_called_with(board.monitor, 'qom-get', path='/machine/lcd',
                                   property='scanning')


if __name__ == '__main__':
    unittest.main()
