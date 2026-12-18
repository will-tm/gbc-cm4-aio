# Board map (mainboard v1.2 schematic)

| CM4 | Net | Peripheral |
| --- | --- | --- |
| GPIO2/3 | SDA1/SCL1 | MAX17048G fuel gauge (U4); ALERT on GPIO6 |
| GPIO4, 7, 8, 9, 12, 16, 17, 23, 24, 25 | BTN_* | SELECT, Y, RIGHT, X, B, A, START, UP, LEFT, DOWN (also on J6) |
| GPIO10, 27, 22 | NAV_* | SLLB510100 navigation switch SW3: up, down, click |
| GPIO5 | PWR_SW | power switch sense (via D9) |
| GPIO11 | PWR_ON | power latch (Q3) |
| GPIO13 | BL_PWM | FAN5333B backlight driver (U2) |
| GPIO14/15 | TXD0/RXD0 | serial test points (PL011 or AUX by pinmux) |
| GPIO18/19/21 | PCM_CLK/FS/DOUT | PCM5102A DAC (U5) to PAM8302A speaker amplifier and headphone jack |
| GPIO26 | DSI1_RESET | display connector J1 |
| DSI1 (4 routed, 2 used) | | display connector J1 |
| SD | | microSD J4 |
| USB2 | | USB-C P1 |
| nLED_PWR, nLED_ACT | | PWR (D5) and ACT (D6) LEDs, board edge |
| nRPIBOOT | | boot mode switch SW4 |

| LED | Side | Lit by |
| --- | --- | --- |
| D11 | front, behind the lens power indicator | +3V3 rail |
| D10 | back | +5V rail |
| D3, D7, D4 | back edge | MCP73871 (U9) ~PG, STAT1, STAT2 |
