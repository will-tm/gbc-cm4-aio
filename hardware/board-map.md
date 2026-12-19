# Board map (mainboard v1.2 schematic)

The Orange Pi CM4 column gives the RK3566 pin at the same connector position.

| CM4 | Orange Pi CM4 | Net | Peripheral |
| --- | --- | --- | --- |
| GPIO2/3 | GPIO4_B4/B5 (I2C2 M1) | SDA1/SCL1 | MAX17048G fuel gauge (U4); ALERT on GPIO6 (GPIO3_D4) |
| GPIO4, 7, 8, 9, 12, 16, 17, 23, 24, 25 | GPIO4_C3, 4_A7, 4_A6, 4_B0, 4_C0, 3_D5, 3_C6, 4_A3, 4_A1, 4_A4 | BTN_* | SELECT, Y, RIGHT, X, B, A, START, UP, LEFT, DOWN (also on J6) |
| GPIO10, 27, 22 | GPIO4_B2, 4_A0, 4_A2 | NAV_* | SLLB510100 navigation switch SW3: up, down, click |
| GPIO5 | GPIO4_A5 | PWR_SW | power switch sense (via D9) |
| GPIO11 | GPIO4_B3 | PWR_ON | power latch (Q3) |
| GPIO13 | GPIO3_D7 | BL_PWM | FAN5333B backlight driver (U2) |
| GPIO14/15 | GPIO0_D1/D0 (UART2 M0) | TXD0/RXD0 | serial test points (PL011 or AUX by pinmux) |
| GPIO18/19/21 | GPIO3_C7/D0/D1 (I2S1 M1) | PCM_CLK/FS/DOUT | PCM5102A DAC (U5) to PAM8302A speaker amplifier and headphone jack |
| GPIO26 | GPIO3_D3 | DSI1_RESET | display connector J1 |
| DSI1 (4 routed, 2 used) | MIPI_DSI_TX1 | | display connector J1 |
| SD | SDMMC0 | | microSD J4 |
| USB2 | USB_OTG0 | | USB-C P1 |
| nLED_PWR, nLED_ACT | GPIO0_C0, GPIO0_C1 | | PWR (D5) and ACT (D6) LEDs, board edge |
| nRPIBOOT | BOOT-SW | | boot mode switch SW4 |

| LED | Side | Lit by |
| --- | --- | --- |
| D11 | front, behind the lens power indicator | +3V3 rail |
| D10 | back | +5V rail |
| D3, D7, D4 | back edge | MCP73871 (U9) ~PG, STAT1, STAT2 |
