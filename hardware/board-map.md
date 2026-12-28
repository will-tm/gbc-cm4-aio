# Board map

Two mainboards: [v2.0](#mainboard-v20-rk3506g2) carries an RK3506G2 and is the KiCad project in `mainboard-rk3506/`;
[v1.2](#mainboard-v12-compute-module-4) carries a Compute Module 4 and is the project in `mainboard/`. Every image is for
v1.2, PaperPlane's for v2.0 too.

## Mainboard v2.0 (RK3506G2)

U12 is the RK3506G2 (QFN128, 128 MB DDR3L inside). Every GPIO below sits in a 3.3 V domain. At reset PWR_SW, ALERT, TXD0
and RXD0 are pulled up, all others down; the button, NAV_* and SD_DET contacts close to ground and need the SoC's pull-up.

| Pin | GPIO | Net | Peripheral |
| --- | --- | --- | --- |
| 16, 17 | GPIO0_A5, A4 | SDA1, SCL1 | MAX17048G fuel gauge (U4) |
| 21 | GPIO0_A0 | ALERT | U4, open drain |
| 19 | GPIO0_A2 | PWR_SW | power switch sense (via D9), low = on |
| 29 | GPIO3_B3 | PWR_ON | power latch (Q3): high keeps the board on after the switch opens |
| 125 | GPIO0_C5 | CPU_PWM | trims VDD_CPU: 1.10 V at 0 %, 0.87 V at 100 %, 0.95 V while the pin is an input |
| 128 | GPIO0_C2 | BL_PWM | FAN5333A backlight driver (U2) |
| 97 | GPIO1_B2 | DSI1_RESET | display connector J1 |
| 98 | GPIO1_B3 | WIFI_PWR_EN | CHIP_EN of the Wi-Fi module (U20), R60 holds it low |
| 26, 30, 27, 31 | GPIO3_B6, B2, B5, B1 | BTN_A, B, X, Y | SW9, SW8, SW13, SW12 and J6 |
| 32, 33 | GPIO3_B0, A7 | BTN_START, SELECT | SW10, SW11 and J6 |
| 108, 106, 104, 113 | GPIO1_C4, C2, C0, C6 | BTN_UP, DOWN, LEFT, RIGHT | SW2, SW5, SW7, SW6 and J6 |
| 99, 101, 100 | GPIO1_B4, B6, B5 | NAV_UP, DOWN, CLICK | SLLB510100 navigation switch SW3 |
| 46, 45, 43 | GPIO2_B4, B5, B7 (SAI3) | PCM_CLK, FS, DOUT | PCM5100A DAC (U5) to PAM8302A speaker amplifier and headphone jack |
| 20 | GPIO0_A1 | ACT_LED | ACT LED (D6), low = lit |
| 28 | GPIO3_B4 | SD_DET | card switch of J4, low = card present |
| 123, 124 | GPIO0_C7, C6 (UART0) | RXD0, TXD0 | serial test points RX1, TX1 |
| 53 to 59 | GPIO2_A0 to A5 (FSPI) | FSPI_* | W25N02KVZEIR 256 MB SPI NAND flash (U13) |
| 35 to 41 | GPIO3_A0 to A5 (SDMMC) | SD_* | microSD J4, through the ESD arrays U22 and U23 |
| 71, 72 | USB 2.0 OTG0 | USB_N, USB_P | USB-C P1 |
| 73, 74 | USB 2.0 OTG1 | WIFI_USB_N, WIFI_USB_P | FCU760KAAMD Wi-Fi and Bluetooth module (U20, AIC8800D80) |
| 77 to 82 | MIPI DSI, two lanes | DSI1_* | display connector J1 |
| 63 | SARADC_IN0 | BOOT | boot button SW4: held down at reset, start from the microSD card, else maskrom download over USB-C |
| 62 | SARADC_IN1 | RECOVERY | test point REC1 |

The display connector has two DSI lanes wired. The LT031MDZ4000 adapter uses two; the LS029B3SX02 adapter needs four and does
not work with this board.

| Supply | Volt | From | On |
| --- | --- | --- | --- |
| +5V | 4.99 | TPS61022 boost (U10) | with the power switch or PWR_ON |
| VDD_CPU | 0.95 | TPS62A02P (U14) | with +5V |
| +0V9 | 0.91 | TPS62A02P (U15) | with +5V |
| +1V35 | 1.34 | TPS62A02P (U16) | when VDD_CPU and +0V9 are good |
| +3V3 | 3.33 | TPS628502 (U17) | 200 ms after +1V35 is good (U21) |
| +1V8 | 1.80 | U18 | with +3V3 |
| +2V8 | 2.85 | U1 | with +3V3 |
| +3V3A | 3.33 | +3V3 through FB1 | with +3V3 |

U19 releases the reset when +3V3 has been up for its delay. When one of the core supplies fails or +5V falls below 4.0 V, U21
switches +3V3 off for 200 ms, and D14 pulls the reset low with it.

| LED | Side | Lit by |
| --- | --- | --- |
| D11 | front, behind the lens power indicator | +3V3 rail |
| D5 | back, board edge (PWR) | +3V3 rail |
| D6 | back, board edge (ACT) | ACT_LED |
| D10 | back | +5V rail |
| D3, D7, D4 | back edge | MCP73871 (U9) ~PG, STAT1, STAT2 |

### Copper and impedance

Four layers, 1.6 mm, JLCPCB stackup JLC04161H-3313 with its free impedance control of ±20 %: signals on F.Cu and B.Cu, +3V3,
+5V and 0.9 V regions on In1, an unbroken ground plane on In2.

| Lines | Impedance | Width / gap | Lengths |
| --- | --- | --- | --- |
| DSI1_* pairs | 100 ohm differential | 0.13 / 0.22 mm | pair within 0.35 mm, data to clock within 1 mm; 28 mm long |
| USB_N, USB_P | 90 ohm differential | 0.16 / 0.19 mm | pair within 0.5 mm; 28 mm |
| WIFI_USB_N, WIFI_USB_P | 90 ohm differential | 0.16 / 0.19 mm | pair within 0.5 mm; 21 mm |
| antenna feed | 50 ohm | 0.16 mm | - |
| SD_*, FSPI_* | 50 ohm | 0.16 mm | to the clock within 3 mm and 5.5 mm |

### Assembly

- The back carries the parts, the front only D11. The shell's rubber pads press the bare contacts J6; the tact switches
  SW2 and SW5 to SW13 in the same places are not fitted, and neither are C90 and R10.
- Every part has its order number in the schematic, except SW1. Group the parts list by that number: the LEDs, and the 10 uF
  capacitors, share value and footprint but are different parts.
- At JLCPCB: Standard PCBA; stackup JLC04161H-3313 with the free impedance control of ±20 %; vias tented, neither plugged nor
  filled; ENIG; no black or white solder mask, whose webs would be too narrow at U10.
- Stencil: on the back 0.10 mm for U12's 0.35 mm pitch, with a 0.15 mm step at the Wi-Fi module U20; on the front 0.13 mm
  for D11.
- Check rotation, offset and pin 1 of every part in the placement preview. Pad 1 of D3 to D7 and D10 is the cathode, which
  Kento's drawing calls 2: the green cathode mark lies on pad 1. D14 the wrong way round puts 5 V on the SoC's reset pin.
- AE1's dot points to the top edge, towards C89; JLCPCB's part is turned by 90 degrees against the footprint. The other way
  round the antenna is mistuned, which no continuity test shows. Its copper without mask openings stays covered.
- The seven plated 0.2 mm holes in AE1 and U9 are vias, tented like the others. Under U9 and U12 the solder mask opens in
  windows and covers the vias between them: have it made as drawn.
- X-ray of U12, for its exposed pad.
- J2 is soldered by hand or selectively, because its pins come out beside the bare contacts of J6. No board cleaning: SW4
  must not be washed.
- U20 takes one reflow at up to 246 °C, so the front goes first. D11 takes two, which the two sides use up.
- The fiducials are on the panel's rails along the top and bottom edges. Break-off tabs at the top edge only right of J1,
  48.1 to 53.1 mm and 62.1 to 67.1 mm from the board's left edge, seen from the front.
- P1's land pattern has two slots 0.10 mm from the board edge and ground pads 0.19 mm from the locating holes: accept both
  in the CAM question. Accept the pads narrower than 0.25 mm too, 0.18 mm at U12 and 0.20 mm at U10, U22 and U23, and have
  none of them widened.
- The names on the legend are 0.7 mm high, in lines of 0.15 mm, where JLCPCB asks for 1 mm: accept that in the CAM
  question too.
- L10, L11, C89, C90 and C119 match the antenna (AE1); their values come from a simulation of this corner in the closed shell
  and are to be trimmed there with a network analyser.

### Before ordering

- Measure the room in the shell, whose limits are taken from photos: over U20 above the cartridge slot, over L8, at the
  right middle screw post, over R7, R8, R16 and R35 at the battery opening, and 1.3 mm over U6.
- Measure how far the display's metal reaches to the left: the antenna is laid out for 5 mm between it and the board's left
  edge, and 2 mm less costs 2 dB at 2.4 GHz.
- Check in the shell that an inserted microSD card can still be gripped: J4 has no ejector, and the card ends 5.9 mm inside the
  board's edge, against 2.0 mm on v1.1.
- Have a switch for SW1: v1.1 has the same land in the same place, so its switch fits. It has to stay in both positions,
  which the XKB SK-1391L, made for this land, does not.
- Compare U20's land pattern and its pins 16 and 17, which are left open, with Quectel's Hardware Design and Footprint
  documents for the FCU760K (login needed).
- Measure the exposed pad of an RK3506G2: the footprint has the 7.8 x 7.0 mm of datasheet 1.3 and later, older ones say
  9.1 x 9.1 mm.
- Put an insulating film under the battery if it touches the board: VIN runs there on B.Cu.

### First board

| Check | Expected |
| --- | --- |
| D14 with a diode tester, before the first power-up | conducts only from RST1 to pin 2 of U21 |
| First power-up from a bench supply at J7, without USB, limited to 0.5 A and then to 1.5 A; D12 passes a short on +5V by U10's current limit | supplies come up in the order of the table above |
| +3V3 at U19 while the Wi-Fi module transmits | above 3.15 V; U19 resets the SoC at 3.02 to 3.14 V |
| +3V3, U17's enable and RST1 after one of the core supplies was switched off for a moment | +3V3 below 0.7 V for 1 ms or more before it returns, for the NAND flash; RST1 low from the fault until 200 ms after that |
| BOOT at R48, against 1V8 | at most 20 mV below it; 0.98 V with SW4 held down |
| Wi-Fi noise floor with the display on and off | the same; AE1 stands beside the display's connector |
| DSI1_BL_K at R13 at full brightness | 0.24 to 0.30 V; higher means that the LED current is not regulated |
| VBUS1 while a USB-C cable is plugged in | below 7 V, the limit of U9 |
| +5V0 and the battery current at 3.4 V with a game, sound, Wi-Fi and full brightness | above 4.75 V; U9 can pass 2 A, and Microchip recommends 1 A as a lasting load |

## Mainboard v1.2 (Compute Module 4)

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
