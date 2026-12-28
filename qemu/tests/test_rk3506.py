"""The RK3506 mainboard's parts, driven through the SoC's registers by qtest and QMP."""
from pathlib import Path
import hashlib
import hmac
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
GPIO = [0xff940000, 0xff870000, 0xff1c0000, 0xff1d0000]
PULL = [0xff950200, 0xff660210, 0xff4d8220, 0xff4d8230]
DR, DDR, EXT_PORT = 0x00, 0x08, 0x70
I2C1, SFC, SARADC, CRU = 0xff050000, 0xff488000, 0xff4e8000, 0xff9a0000
PMUGRF, IOC0, PMUCRU, PWM0 = 0xff910000, 0xff950000, 0xff9b0000, 0xff930000
SAI3, DMAC1 = 0xff4a0000, 0xff008000
CRYPTO, VOP, DSI = 0xff700000, 0xff600000, 0xff640000
DRAM_CONTROLLER, RAM = 0xff270000, 0x1000000
# hardware/board-map.md of mainboard v2.0: bank, group and number
KEYS = {'up': '1C4', 'down': '1C2', 'left': '1C0', 'right': '1C6',
        'a': '3B6', 'b': '3B2', 'x': '3B5', 'y': '3B1', 'start': '3B0', 'select': '3A7',
        'nav_up': '1B4', 'nav_down': '1B6', 'nav_click': '1B5'}
POWER_SWITCH, POWER_HOLD, ACT_LED = '0A2', '3B3', '0A1'
LCD_RESET, BACKLIGHT, SD_DETECT, WIFI_POWER = '1B2', '0C2', '3B4', '1B3'
CPU_PWM = '0C5'
LED_ON, LED_ACT = 0b111, 0b1000     # 3V3, 5V and PWR; ACT
PAGE, SPARE, PAGES, BLOCKS = 2048, 128, 64, 2048
# An unpacked firmware package for SPI NAND: tools/nand_image.py's FIRMWARE
FIRMWARE = os.environ.get('GBC_RK3506_FIRMWARE')


class Machine:
    """The board with its CPUs stopped: read() and write() are the bus"""
    def __init__(self, *args):
        self.dir = tempfile.TemporaryDirectory(dir=ROOT / '.state')
        self.proc = subprocess.Popen(
            [str(ROOT / 'qemu-src/build/qemu-system-aarch64'), '-M', 'gbc-rk3506-aio',
             '-display', 'none', '-serial', 'none', '-no-shutdown', '-accel', 'qtest',
             '-qtest', 'stdio', '-qtest-log', '/dev/null',
             '-qmp', 'unix:monitor,server=on,wait=off', *args],
            cwd=self.dir.name, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.step(1)                # QEMU is up once it answers
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(10)
        self.sock.connect(self.dir.name + '/monitor')
        self.mon = self.sock.makefile('rb')
        self.mon.readline()
        self.qmp('qmp_capabilities')
        self.write(DRAM_CONTROLLER, 1)      # DDR3: the RAM answers

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.proc.kill()
        self.proc.communicate()
        self.mon.close()
        self.sock.close()
        self.dir.cleanup()

    def qtest(self, line):
        self.proc.stdin.write(line + '\n')
        self.proc.stdin.flush()
        reply = self.proc.stdout.readline().split()
        assert reply and reply[0] == 'OK', (line, reply)
        return reply[1] if len(reply) > 1 else None

    def step(self, ns):
        self.qtest(f'clock_step {ns}')

    def read(self, addr):
        return int(self.qtest(f'readl {addr:#x}'), 0)

    def write(self, addr, *values):
        for i, value in enumerate(values):
            self.qtest(f'writel {addr + i * 4:#x} {value:#x}')

    def load(self, addr, data):
        self.qtest(f'write {addr:#x} {len(data):#x} 0x{data.hex()}')

    def dump(self, addr, size):
        return bytes.fromhex(self.qtest(f'read {addr:#x} {size:#x}')[2:])

    def qmp(self, command, **arguments):
        self.sock.sendall(json.dumps({'execute': command, 'arguments': arguments}).encode() + b'\n')
        while True:
            reply = json.loads(self.mon.readline())
            assert 'error' not in reply, reply
            if 'return' in reply:
                return reply['return']

    def get(self, name):
        return self.qmp('qom-get', path='/machine', property=name)

    def set(self, name, value):
        self.qmp('qom-set', path='/machine', property=name, value=value)

    @staticmethod
    def pin(name):
        return int(name[0]), 'ABCD'.index(name[1]) * 8 + int(name[2])

    def level(self, name):
        bank, n = self.pin(name)
        return self.read(GPIO[bank] + EXT_PORT) >> n & 1

    def drive(self, name, level):
        bank, n = self.pin(name)
        for reg, value in ((DR, level), (DDR, 1)):
            self.write(GPIO[bank] + reg + n // 16 * 4, (1 << 16 | value) << n % 16)

    def pull_up(self, name):
        bank, n = self.pin(name)
        self.write(PULL[bank] + n // 8 * 4, (3 << 16 | 1) << n % 8 * 2)

    def pwm(self, name, channel, duty):
        """Start a channel of PWM0, period 1000, on a pad of bank 0 by way of the IO matrix"""
        n = self.pin(name)[1]
        self.write(PMUGRF + 0x80 + n * 4, 0x7f << 16 | 0x1e + channel)
        self.write(IOC0 + n // 4 * 4, (0xf << 16 | 7) << n % 4 * 4)
        self.write(PWM0 + channel * 0x1000 + 0x10, 1000, duty)
        self.write(PWM0 + channel * 0x1000 + 0x04, 7 << 16 | 7, 0, 0xf << 16 | 1 << 2 | 1)
        self.write(PWM0 + channel * 0x1000 + 0x04, 1 << 18 | 1 << 2)


class RK3506(unittest.TestCase):
    def test_controls(self):
        with Machine() as m:
            for pin in KEYS.values():
                self.assertFalse(m.level(pin))      # pulled down out of reset
                m.pull_up(pin)
            for name in KEYS:
                for down in (True, False):
                    m.set('key-' + name, down)
                    low = {k for k, pin in KEYS.items() if not m.level(pin)}
                    self.assertEqual(low, {name} if down else set())

    def test_power(self):
        with Machine() as m:
            self.assertFalse(m.level(POWER_SWITCH))
            self.assertEqual(m.get('leds'), LED_ON)
            m.drive(ACT_LED, 0)
            self.assertEqual(m.get('leds'), LED_ON | LED_ACT)
            m.drive(ACT_LED, 1)
            self.assertEqual(m.get('leds'), LED_ON)
            # The latch holds the rails once the switch opens
            m.drive(POWER_HOLD, 1)
            m.set('power-switch', False)
            self.assertTrue(m.level(POWER_SWITCH))
            self.assertTrue(m.qmp('query-status')['running'])
            m.drive(POWER_HOLD, 0)
            for _ in range(20):
                if m.qmp('query-status')['status'] == 'shutdown':
                    break
            else:
                self.fail('the latch did not cut power')

    def test_wifi_power(self):
        with Machine() as m:
            def attached():
                m.step(10 ** 9)
                return m.qmp('qom-get', path='/machine/wlan', property='attached')

            self.assertFalse(attached())            # CHIP_EN is held low
            for level in (1, 0):
                m.drive(WIFI_POWER, level)
                self.assertEqual(attached(), bool(level))

    def test_boot_button(self):
        def sample():
            m.write(CRU + 0xa4c, 1 << 16 | 1, 1 << 16)      # Linux resets it for each
            m.write(SARADC + 0x104, 1 << 16 | 1)
            m.write(SARADC, 0x3f << 16 | 1 << 5 | 1 << 4)
            m.step(1000000)
            self.assertEqual(m.read(SARADC + 0x110) & 1, 1)
            return m.read(SARADC + 0x120)

        with Machine() as m:
            self.assertEqual(sample(), 1023)
            m.set('key-boot', True)
            self.assertAlmostEqual(sample() * 1800 / 1024, 980, delta=2)

    def test_fuel_gauge(self):
        def register(reg):
            for con in (1 | 1 << 1 | 1 << 3, 1 | 1 << 1):   # START, then none
                m.write(I2C1, con)
            m.write(I2C1 + 0x08, 1 << 24 | 0x36 << 1, 1 << 24 | reg)
            m.write(I2C1 + 0x14, 2)
            value = m.read(I2C1 + 0x200)
            m.write(I2C1, 1 | 1 << 4)
            return (value & 0xff) << 8 | value >> 8 & 0xff

        with Machine() as m:
            self.assertEqual(register(0x08) & 0xfff0, 0x0010)
            self.assertAlmostEqual(register(0x02) * 78.125, m.get('battery-uv'), delta=100)
            self.assertAlmostEqual(register(0x04) / 256, m.get('battery-soc'), delta=1)

    def test_picture(self):
        size, porch = 720, 40
        end = porch + size
        with Machine() as m:
            row = b''.join(bytes((x & 255, x >> 2 & 255, 200, 255)) for x in range(size))
            for y in range(size):
                m.load(RAM + y * len(row), row[:-4] + bytes((y & 255, y >> 8, 0, 255)))
            m.drive(LCD_RESET, 0)
            m.drive(BACKLIGHT, 1)
            m.write(DSI + 0xa0, 7)
            m.write(DSI + 0x04, 1)
            for command in (0x11, 0x29):            # out of sleep, display on
                m.write(DSI + 0x6c, command << 8 | 0x05)
            m.write(DSI + 0x34, 0)
            m.write(VOP + 0x100, *[(end + porch) << 16 | 4, porch << 16 | end] * 2)
            m.write(VOP + 0x20, 1 << 24)
            m.write(VOP + 0x90, 1)                  # the window, ARGB8888
            m.write(VOP + 0x98, size)
            m.write(VOP + 0xa0, RAM, (size - 1) << 16 | size - 1, porch << 16 | porch)
            m.write(VOP + 0x18, 0)
            m.write(VOP, 1)
            m.step(40000000)
            picture = Path(m.dir.name, 'lcd.ppm')
            m.qmp('screendump', filename=str(picture))
            head, pixels = picture.read_bytes().split(b'255\n', 1)
            self.assertEqual(head.split(), [b'P6', b'720', b'720'])
            line = b''.join(bytes((200, x >> 2 & 255, x & 255)) for x in range(size - 1))
            for y in (0, 1, 255, 300, 719):
                got = pixels[y * size * 3:(y + 1) * size * 3]
                self.assertEqual(got, line + bytes((0, y >> 8, y & 255)), y)

    def test_backlight(self):
        with Machine() as m:
            def lit():
                return m.get('backlight-ppm')

            self.assertEqual(lit(), 0)
            for level in (1, 0):
                m.drive(BACKLIGHT, level)
                self.assertEqual(lit(), level * 1000000)
            m.pwm(BACKLIGHT, 0, 200)
            self.assertEqual(lit(), 200000)
            m.write(PWM0 + 0x14, 700)               # waits for the update
            self.assertEqual(lit(), 200000)
            m.write(PWM0 + 0x04, 1 << 18 | 1 << 2)
            self.assertEqual(lit(), 700000)
            m.write(PWM0 + 0x0c, 0xc << 16 | 1 << 3)    # inverted
            m.write(PWM0 + 0x04, 1 << 18 | 1 << 2)
            self.assertEqual(lit(), 300000)
            m.write(PWM0 + 0x04, 3 << 16)           # off: at its idle level
            self.assertEqual(lit(), 1000000)

    def test_cpu_supply(self):
        with Machine('-d', 'guest_errors', '-D', 'log') as m:
            def supply():
                return m.get('vdd-cpu-uv')

            def complaints():
                return Path(m.dir.name, 'log').read_text().count('the CPUs run at')

            self.assertEqual(supply(), 950000)
            m.write(PMUCRU, 0xffff << 16 | 2 << 12 | 125, 0xffff << 16 | 1 << 6 | 1)
            m.write(CRU + 0x280, 3 << 16 | 1)       # the GPLL, 1500 MHz
            self.assertEqual(complaints(), 1)
            for level, uv in ((0, 1100000), (1, 870000)):
                m.drive(CPU_PWM, level)
                self.assertEqual(supply(), uv)
            self.assertEqual(complaints(), 2)
            m.pwm(CPU_PWM, 1, 220)                  # 1050 mV, less a step
            self.assertEqual(supply(), 1049400)
            m.write(CRU + 0x33c, 0x1f << 16 | 1)    # half the clock
            m.pwm(CPU_PWM, 1, 850)
            self.assertEqual(supply(), 904500)
            self.assertEqual(complaints(), 2)
            m.write(CRU + 0x33c, 0x1f << 16)
            self.assertEqual(complaints(), 3)
            m.write(CRU + 0x33c, 1 << 24 | 1 << 8)  # the PVTPLL
            self.assertEqual(complaints(), 3)

    def test_sound(self):
        frames = bytes(i * 7 + i // 256 & 255 for i in range(4 * 1024))
        with Machine('-chardev', 'file,id=pcm-out,path=pcm') as m:
            m.load(RAM + 0x1000, frames)
            # 128 times: wait for request 6, move 8 words to TXDR
            program = (b'\xbc\x01' + (1 | 2 << 1 | 7 << 4 | 2 << 15 | 7 << 18).to_bytes(4, 'little') +
                       b'\xbc\x00' + (RAM + 0x1000).to_bytes(4, 'little') +
                       b'\xbc\x02' + (SAI3 + 0x30).to_bytes(4, 'little') +
                       b'\x20\x7f' b'\x32\x30\x04\x2b\x30' b'\x38\x05' b'\x00')
            m.load(RAM, program)
            m.write(DMAC1 + 0xd08, 0xa0 << 16, RAM)
            m.write(DMAC1 + 0xd04, 0)
            # MCLK is V0PLL / 96, 12.288 MHz, a bit clock 8 of them and a frame 32 of those
            m.write(CRU + 0x280, 3 << 18 | 1 << 2)
            m.write(CRU + 0x3d0, 0xfff << 16 | 1 << 8 | 95)
            m.write(SAI3, 1 << 11 | 15 << 5 | 15, 31)
            m.write(SAI3 + 0x18, 7 << 3)
            self.assertEqual(m.read(SAI3 + 0x70), 0x24013506)
            self.assertEqual(m.read(SAI3 + 0x6c), 0b111)    # all idle
            m.write(SAI3 + 0x24, 1 << 8 | 16)
            m.step(1000)
            self.assertEqual(m.read(SAI3 + 0x1c), 24)       # above 16 words it asks for none
            m.write(SAI3 + 0x10, 0b111)
            self.assertEqual(m.read(SAI3 + 0x6c), 0b100)
            m.step(10 ** 9 * 1023 // 48000)
            self.assertLess(m.read(SAI3 + 0x1c), 3)
            m.step(10 ** 9 * 3 // 48000)
            self.assertEqual(m.read(SAI3 + 0x1c), 0)
            sound = Path(m.dir.name, 'pcm').read_bytes()
            self.assertEqual(sound, b''.join(
                b'PCM1' + (48000).to_bytes(4, 'little') + frames[i:i + 1024]
                for i in range(0, 4096, 1024)))
            # No more data: an underrun, until it is cleared
            m.write(SAI3 + 0x28, 1 << 1)
            m.step(200000000)
            self.assertEqual(m.read(SAI3 + 0x2c) & 2, 2)
            m.write(SAI3 + 0x10, 0b011)
            m.write(SAI3 + 0x28, 1 << 2)
            self.assertEqual(m.read(SAI3 + 0x2c) & 2, 0)
            self.assertEqual(m.read(SAI3 + 0x6c), 0b110)

    def test_flash(self):
        def command(opcode, address=None, bits=0, dummy=0, data=b'', size=0):
            """One serial flash instruction: opcode, address, dummy clocks, data"""
            m.write(SFC + 0x18, max(bits, 1) - 1)
            m.write(SFC + 0x88, 1, len(data) or size)
            m.write(SFC + 0x100, opcode | dummy << 8 | bool(data) << 12 | bool(bits) * 3 << 14)
            if bits:
                m.write(SFC + 0x104, address)
            if data:
                m.load(RAM, data)
            if data or size:
                m.write(SFC + 0x84, RAM)
                m.write(SFC + 0x80, 1)
            return m.dump(RAM, size) if size else None

        def status(register):
            return command(0x0f, register, 8, size=1)[0]

        def program(page, data):
            command(0x06)
            command(0x02, 0, 16, data=data)
            command(0x10, page, 24)
            self.assertEqual(status(0xc0), 0)

        def read(page, size):
            command(0x13, page, 24)
            return command(0x03, 0, 16, dummy=8, size=size)

        block, page = 5, 5 * PAGES + 3
        first = bytes(i * 5 & 255 for i in range(PAGE + SPARE))
        second = bytes(i * 3 & 255 for i in range(PAGE + SPARE))
        both = bytes(a & b for a, b in zip(first, second))
        with tempfile.NamedTemporaryFile(dir=ROOT / '.state') as image:
            image.truncate(BLOCKS * PAGES * (PAGE + SPARE))
            with Machine('-drive', f'if=mtd,format=raw,file={image.name}') as m:
                self.assertEqual(command(0x9f, dummy=8, size=3), b'\xef\xaa\x22')
                command(0x06)
                command(0xd8, block * PAGES, 24)
                self.assertEqual(status(0xc0), 1 << 2)  # all blocks start protected
                command(0x1f, 0xa0, 8, data=b'\0')
                command(0x06)
                command(0xd8, block * PAGES, 24)
                self.assertEqual(status(0xc0), 0)
                self.assertEqual(read(page, PAGE + SPARE), b'\xff' * (PAGE + SPARE))
                program(page, first)
                self.assertEqual(read(page, PAGE + SPARE), first)
                program(page, second)                   # clears bits, sets none
                self.assertEqual(read(page, PAGE + SPARE), both)
                m.qmp('quit')
                m.proc.wait(10)
            image.seek(page * (PAGE + SPARE))
            self.assertEqual(image.read(PAGE + SPARE), both)

    @unittest.skipUnless(FIRMWARE, 'needs GBC_RK3506_FIRMWARE, a firmware folder')
    def test_boot(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.state') as tmp:
            subprocess.run([sys.executable, '-I', ROOT / 'tools/nand_image.py', FIRMWARE,
                            tmp + '/nand.img'], check=True)
            serial = Path(tmp, 'serial')
            with subprocess.Popen(
                    [ROOT / 'qemu-src/build/qemu-system-aarch64', '-M', 'gbc-rk3506-aio',
                     '-display', 'none', '-monitor', 'none', '-serial', f'file:{serial}',
                     '-drive', f'if=mtd,format=raw,file={tmp}/nand.img']) as proc:
                try:
                    deadline = time.monotonic() + 60
                    while not serial.exists() or b'login:' not in serial.read_bytes():
                        self.assertIsNone(proc.poll())
                        self.assertLess(time.monotonic(), deadline, 'no login prompt')
                        time.sleep(.2)
                finally:
                    proc.kill()

    # Message lists of a crypto descriptor: source, length, user bits, control
    START, LAST, END, PAUSE = 1 << 1, 1 << 2, 1 << 0, 1 << 1

    def descriptors(self, m, items, at=RAM):
        for i, (src, size, user, control) in enumerate(items):
            here = at + i * 32
            m.write(here, src, size, 0, 0, user, 0, control | 1 << 10, here + 32)

    def digest(self, m, size):
        self.assertEqual(m.read(CRYPTO + 0x0c), 1 << 2)     # source done, no error
        m.write(CRYPTO + 0x0c, 1 << 2)
        return b''.join(m.read(CRYPTO + 0x3a0 + i).to_bytes(4, 'big') for i in range(0, size, 4))

    def test_hash(self):
        data = bytes(i * 7 + i // 256 & 255 for i in range(5000))
        source = RAM + 0x10000
        with Machine() as m:
            m.load(source, data)
            for mode, name in enumerate(('sha1', 'md5', 'sha256', 'sha224')):
                size = hashlib.new(name).digest_size
                for n in (1, 55, 56, 64, 119, 120, 4096, 5000):
                    with self.subTest(name, n=n):
                        m.write(CRYPTO + 0x48, 0xffff0000 | mode << 4 | 1 << 2 | 1)
                        # In two pieces, so that blocks lie across them
                        cut = n // 3
                        self.descriptors(m, [(source, cut or 1, self.START, 0),
                                             (source + cut, n - cut, self.LAST, self.END)]
                                         if cut else
                                         [(source, n, self.START | self.LAST, self.END)])
                        m.write(CRYPTO + 0x14, RAM)
                        m.write(CRYPTO + 0x10, 1 << 16 | 1)
                        self.assertEqual(self.digest(m, size),
                                         hashlib.new(name, data[:n]).digest())
                # Two messages in turn: the first waits in the saved state
                control = 0xffff0000 | mode << 4 | 1 << 3 | 1 << 2 | 1
                key = bytes(range(1, 65))
                m.write(CRYPTO + 0x180, *(int.from_bytes(key[i:i + 4], 'big')
                                          for i in range(0, 64, 4)))
                m.write(CRYPTO + 0x48, control)
                self.descriptors(m, [(source, 1024, self.START, self.PAUSE)])
                m.write(CRYPTO + 0x14, RAM)
                m.write(CRYPTO + 0x10, 1 << 16 | 1)
                self.digest(m, 0)
                saved = [m.read(CRYPTO + 0x700 + i * 4) for i in range(26)]
                self.descriptors(m, [(source + 5, 300, self.START | self.LAST, self.END)])
                m.write(CRYPTO + 0x10, 1 << 16 | 1)
                self.assertEqual(self.digest(m, size), hmac.digest(key, data[5:305], name))
                m.write(CRYPTO + 0x700, *saved)
                self.descriptors(m, [(source + 1024, 3000, self.LAST, self.END)])
                m.write(CRYPTO + 0x10, 1 << 16 | 1)
                self.assertEqual(self.digest(m, size), hmac.digest(key, data[:4024], name))


if __name__ == '__main__':
    unittest.main()
