# P2 Sun Sensor

A sun-position sensor with no moving parts, built on the Parallax Propeller 2 (P2)

![Project Maintenance][maintenance-shield]
[![License][license-shield]](LICENSE)

## Table of Contents

On this Page:
- [The Project](#the-project) - what this is and where it stands
- [Hardware](#hardware) - the parts and the sensor head
- [Wiring](#wiring) - the photodiode channel, the pin map and the RTC
- [The Programs](#the-programs) - what is in **src/** and **tools/**
- [Building and Running](#building-and-running) - compile, load, set the clock, run a bench session
- [Known Issues](#known-issues) - what is not done or not proven yet
- [How to Contribute](#how-to-contribute) - issues, pull requests and the style check

Additional pages:
- [Design and Specification](DOCs/SPEC.md) - how it works and why it is built this way

## The Project

The point of this project is to measure where the Sun is throughout the day without a tracker. Instead of servos pointing one sensor at the Sun, nine photodiodes face fixed directions on an octagonal head, and the P2 reads each one with its own pin's built-in ADC. Each photodiode's output falls off roughly with the cosine of the angle to the Sun, so the pattern of readings across the nine tells us which way the Sun is. Our target is about 5 degrees of accuracy.

We are working through it in steps:

| Step | What | Status |
|---|---|---|
| 1 | Characterize the photodiodes on the bench (3 test sockets plus a reference) | program written, not yet run on hardware |
| 2 | Capture all nine sensors to the P2 Edge's flash, with UTC timestamps | not started |
| 3 | Copy captured logs from flash to a microSD card | not started |
| - | Set the real-time clock from the host computer | **WORKING** |

The photodiodes are inexpensive, not brand-name parts, so before trusting nine of them we check that they behave consistently. The plan for that is in [Design and Specification](DOCs/SPEC.md#characterization-plan).

## Hardware

| Part | Notes |
|---|---|
| Parallax Propeller 2 **P2 Edge** Module on a mini breadboard | P0-P15 are free for the sensors |
| BPW34 PIN photodiodes | 9 for the head, plus spares for screening |
| Parallax **P2 RTC Add-on Board (#64013)** | NXP PCF8523 clock with a rechargeable backup cell; holds UTC |
| Resistors and capacitors | per channel: one load resistor (socketed) and one 100 nF capacitor |

The sensor head is an octagonal truncated pyramid: eight slanted side faces plus a flat top face, each with a two-hole footprint for one photodiode. The 3D designs are in **DOCs/Designs-3D/** (**01-shell.step**, **02-bottom-plate.step**).

<p align="center"><img src="DOCs/images/sensor-mount.png" width="500"></p>

**Figure 1**: The sensor head shell, one photodiode footprint per face.

## Wiring

### One photodiode channel

Every channel is wired the same way:

```text
 3.3 V (VIO rail) ---+
                     | cathode
                   BPW34
                     | anode
 P2 pin -------------+------+----------+
                            |          |
                          220 ohm    100 nF
                            |          |
 GND -----------------------+----------+
```

- The cathode goes to 3.3 V, so the photodiode is reverse-biased.
- The anode goes to the P2 pin, and to ground through the load resistor with the 100 nF capacitor across it.
- Fit the resistor in a socket. **220 ohm** is a first-light value. Once we have measured the full-sun current, we expect to change it to a value between 470 ohm and 1k ohm, so the brightest reading lands near 1.5 to 2 V. Use matched 1% resistors on every channel.
- Return each channel's resistor and capacitor to ground close to its pin.

_Hint:_ to find the cathode, put a meter on its diode-test range. When it reads about 0.4 to 0.6 V, the red probe is on the anode.

### Pin map

| Pin | Bench characterization | Full sensor head |
|---|---|---|
| P0 | test socket A | side face 0 |
| P1 | test socket B | side face 1 |
| P2 | test socket C | side face 2 |
| P3 | reference sensor, fixed facing the Sun | side face 3 |
| P4-P7 | unused | side faces 4-7 |
| P8 | unused | top face |
| P9-P11 | keep free of fast-switching signals | keep free of fast-switching signals |
| P16 / P17 | RTC SCL / SDA | RTC SCL / SDA |
| P58-P61 | on-board flash and microSD | on-board flash and microSD |

**NOTE:** *The P2's pins are powered in groups of four (P0-P3, P4-P7, P8-P11, ...), and each pin's ADC measures against its own group's supply. That is why the four bench channels sit together on P0-P3, and why P9-P11 should stay quiet beside the top-face sensor on P8.*

### Real-time clock

The **P2 RTC Add-on Board** plugs into the accessory header that starts at P16. It uses only P16 (SCL) and P17 (SDA). Power-cycle the board after plugging in the RTC: on my bench, a hot-plugged RTC did not answer until the next power-up.

## The Programs

| Filename | Purpose | Status |
|---|---|---|
| **src/sun_bench.spin2** | Bench characterization: streams timestamped readings of P0-P3 | compiles; not yet run on hardware |
| **src/rtc_set_time.spin2** | Sets the RTC to a compiled-in UTC time, or reads it back | **WORKING** |
| **src/adc_pin_test.spin2** | Reads one channel (P0) and prints microvolts | compiles; not yet run on hardware |
| **src/sun_adc.spin2** | Object: ratiometric single-pin ADC reader | used by the programs above |
| **src/sun_rtc.spin2** | Object: PCF8523 real-time clock driver | used by the programs above |
| **src/sun_i2c.spin2** | Object: minimal I2C bus master for the RTC | used by **sun_rtc** |
| **src/sun_version.spin2** | Object: the firmware version, recorded in one place | used by every program |
| **src/bench_setup_defaults.spin2** | Object: the bench run setup for a hand build | used by **sun_bench** |
| **tools/bench_run.py** | Runs a bench test step by step and saves each step's log | dry runs only; not yet run on hardware |
| **tools/bench_analyze.py** | Reports dark offsets, gains, angular response and rejection flags | tested on synthetic logs; no real data yet |
| **tools/bench_log.py** | Reads a **sun_bench** log for the host tools | tested on synthetic logs |
| **tools/rtc_set_time.py** | Sets the RTC from this computer's clock and reports the error | **WORKING** |
| **tools/sun_version.py** | Reads the firmware version for host tools | **WORKING** |
| **tools/check_style.sh** | Checks every Spin2 source against our coding standard | **WORKING** |

## Building and Running

You need the **pnut-ts** compiler and the **pnut-term-ts** terminal, and Python 3 for the host tools.

Compile and run a program from **src/**:

```bash
cd src
# compile with DEBUG output enabled; writes sun_bench.bin beside the source
pnut-ts -d sun_bench.spin2
# load into the P2's RAM, run it, and log the output until the program says it is done
pnut-term-ts --headless -r sun_bench.bin --end-marker --timeout 120
```

The log lands in **src/logs/**.

### Setting the clock

The RTC holds UTC. From the top of the repository:

```bash
# set the RTC to this computer's UTC time, then report how close it landed
tools/rtc_set_time.py
# read the RTC only and report its drift
tools/rtc_set_time.py --check
```

On my Mac the clock lands within about 0.1 second of the computer's time. With its backup cell, the RTC keeps time while the board is unpowered.

### A bench session

**tools/bench_run.py** runs a characterization test one short capture at a time. Before each step it tells you what to set up (cover the sensors, turn the fixture to the next angle, swap sensors between sockets) and waits for Enter. Then it builds **src/sun_bench.spin2** with that step's setup, runs it, and saves the log under **data/** with a record of the step:

```bash
# from the top of the repository; IDs are the sensors in sockets A, B, C and the reference
tools/bench_run.py dark  --sensors 1,2,3,4 --load-ohms 220     # all four capped
tools/bench_run.py gain  --sensors 1,2,3,4                     # test sensors rotate through the sockets
tools/bench_run.py sweep --sensors 1,2,3,4 --plane 0           # -80 to +80 degrees in 10 degree steps
tools/bench_run.py screen                                      # 0 and 60 degrees for each set you name
```

Each step resets the P2, so the tool first asks whether the board is free. `--dry-run` builds every step without loading anything.

Each sample produces one `BENCH_ROW` line (UTC time and elapsed milliseconds) and one `BENCH_CH` line per channel, carrying microvolts plus the raw ADC counts, so curves can be refit later from the raw log. To build **sun_bench** by hand, edit the defaults in **src/bench_setup_defaults.spin2**.

### Analyzing a session

**tools/bench_analyze.py** turns a session into a report and CSV tables, written into the session's folder:

```bash
# always pass a dark session: the offset belongs to each pin, and it matters most at wide angles
tools/bench_analyze.py data/<gain session>  --dark data/<dark session>
tools/bench_analyze.py data/<sweep 1> data/<sweep 2> --dark data/<dark session>   # also compares the runs
```

| Test | What the report gives you |
|---|---|
| dark | each pin's offset (mean and spread) |
| gain | each sensor's gain and each socket's factor, separated using the socket swaps |
| sweep | response at each angle normalized to 0 degrees, against cos(angle); half-sensitivity angle on each side; a +/- symmetry check |
| screen | each part's 60/0 ratio against the batch (cos 60 = 0.5), and its gain |

Every reading is divided by the reference channel first, so passing clouds cancel. The report ends with its **rejection flags**: asymmetric response, readings that do not repeat between runs, and screening outliers. Gain differences are not flagged, because calibration corrects them.

## Known Issues

- **The load resistor value is not measured yet.** 220 ohm is a starting point until the first full-sun reading tells us the real photocurrent.
- **The RTC driver has not been re-checked on hardware since its rewrite**, which also moved the project to a 320 MHz clock.
- **The ADC method has not been run on hardware yet** (**adc_pin_test**, **sun_bench**).
- **pnut-term-ts cut off the last line before the end marker** in headless runs. The programs wait 200 ms before printing `END_SESSION` to work around it.

## How to Contribute

This is a project supporting our P2 Development Community. Please feel free to contribute to this project. You can contribute in the following ways:

- File **Feature Requests** or **Issues** (describing things you are seeing while using our code) at the [Project Issue Tracking Page](https://github.com/ironsheep/P2-Sun-Sensor/issues)
- Fork this repo and then add your code to it. Finally, create a Pull Request to contribute your code back to this repository for inclusion with the projects code.

Spin2 changes should pass **tools/check_style.sh** before you send them. It checks our Spin2 coding standard, runs on the stock macOS bash with perl, and reads the standard from the path in `SPIN2_GUIDE`.

## Disclaimer and Legal

Parallax, Propeller Spin, and the Parallax and Propeller Hat logos are trademarks of Parallax Inc., dba Parallax Semiconductor

---

## License

Licensed under the MIT License.

Follow these links for more information:

### [Copyright](copyright) | [License](LICENSE)

[maintenance-shield]: https://img.shields.io/badge/maintainer-Iron%20Sheep%20Productions-blue.svg
[license-shield]: https://img.shields.io/badge/License-MIT-yellow.svg
