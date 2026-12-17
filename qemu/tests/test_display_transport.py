#!/usr/bin/env python3
"""Display capture cadence and scanout gating, without a live VM."""

from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'ui'))
import server


class DisplayTransport(unittest.TestCase):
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
