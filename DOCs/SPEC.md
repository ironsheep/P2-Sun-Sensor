# P2 Sun Sensor - Design and Specification

A sun-position sensor with no moving parts, built on the Parallax Propeller 2 (P2)

![Project Maintenance][maintenance-shield]
[![License][license-shield]](../LICENSE)

## Table of Contents

On this Page:
- [Goal](#goal) - what the instrument measures and how well
- [The Sensor Head](#the-sensor-head) - nine photodiodes on fixed faces
- [The Photodiode Channel](#the-photodiode-channel) - the circuit, and how the load resistor is chosen
- [Reading the Channels: the Ratiometric ADC](#reading-the-channels-the-ratiometric-adc) - absolute voltages from the P2's own pin ADCs
- [Timekeeping](#timekeeping) - UTC from a battery-backed RTC
- [Logging and Power Loss](#logging-and-power-loss) - capture to flash, copy out to microSD
- [Characterization Plan](#characterization-plan) - proving the photodiodes before trusting nine of them
- [Clock and Toolchain](#clock-and-toolchain) - the settings every program shares

Additional pages:
- [README](../README.md) - parts, wiring, programs, and how to build and run them

## Goal

Measure the Sun's direction (azimuth and elevation) throughout the day to about **5 degrees**, with nothing that moves. Each photodiode's output falls off roughly with the cosine of the angle between its face and the Sun, so the set of readings across faces pointing in different directions determines the Sun's direction. Every sample is timestamped in UTC, so it can be compared with the Sun's computed position (from pvlib) for that time and place.

## The Sensor Head

- **Shape:** an octagonal truncated pyramid with eight slanted side faces and one flat top face (**DOCs/Designs-3D/01-shell.step**, closed by **02-bottom-plate.step**).
- **Sensors:** one BPW34 PIN photodiode per face, nine in all.
- **Pins:** the eight side faces on P0-P7 (face number equals pin number) and the top face on P8.

## The Photodiode Channel

Each photodiode's cathode goes to the 3.3 V supply, and its anode goes to a P2 pin and to ground through a load resistor with a 100 nF capacitor across it. The photocurrent develops a voltage across the load resistor, and the pin reads that voltage.

- **Reverse bias.** With the cathode on 3.3 V, the photodiode is reverse-biased by 3.3 V minus the pin voltage. The response stays linear as long as the pin voltage stays well below the supply.
- **The 100 nF capacitor** holds the pin's voltage steady while the ADC samples it; it is not there to filter the signal. With a 1k ohm load its time constant is 100 us, far faster than sunlight changes. Averaging is done in software.
- **Choosing the load resistor.** The voltage should use as much of the ADC's 0 to 3.3 V span as is safe. A BPW34 in full sun is *estimated* to deliver roughly 1 to 3 mA; **this has not been measured yet**. With 220 ohm that is only about 0.2 to 0.7 V, and at 80 degrees off-axis the signal falls to around 0.1 V, where the ADC's per-pin offset (below) becomes a large fraction of it. So the plan is to measure the real full-sun current with 220 ohm first, then fit a resistor, probably between 470 ohm and 1k ohm, that puts the brightest reading near **1.5 to 2.0 V**. That leaves at least 1.3 V of reverse bias. The resistor is socketed for this reason, and every channel uses a matched 1% part.

## Reading the Channels: the Ratiometric ADC

Each P2 pin has its own sigma-delta ADC. On its own, a pin ADC reads relative to supply and temperature, both of which drift. The method used here, from Parallax application note P2AN001 (*Single-Pin Instrumentation ADC*), turns it into an absolute measurement:

1. Switch the pin's ADC input to **GIO** (its pin group's ground) and average a set of conversions.
2. Switch it to **VIO** (its pin group's supply) and average.
3. Switch it to the **pin itself** at 1x gain and average.
4. Compute `pin voltage = (pin - GIO) / (VIO - GIO) x 3.3 V`.

All three readings travel the same path through the same ADC, so its offset and gain drift cancel in the ratio.

| Setting | Value | Why |
|---|---|---|
| Smart pin mode | `P_ADC`, SINC2 sampling | each conversion is completed in hardware; no software filtering needed |
| Conversion period | 8,192 clocks (14-bit) | the longest SINC2 sampling period |
| Conversions averaged | 64 per source | about 1.6 ms per source at 320 MHz |
| Conversions discarded after a switch | 3 | the front end and filter settle |
| Input range | 1x only | the 3.16x to 100x ranges are centred near 1.64 V (measured on one part), so they cannot read a ground-referenced signal |

**Limits of the method:**

- **Per-pin offset.** P2AN001 measures an absolute error of up to about 9 mV per pin. It is repeatable, an offset rather than noise, so averaging does not remove it. A dark reading taken on the same pin removes it, and every comparison between sensors is made on the same pin.
- **Pin groups.** P2 pins are powered in silicon groups of four (P0-P3, P4-P7, ...), and a pin's GIO and VIO readings come from its own group's supply. The four bench channels therefore sit in one group (P0-P3). The Edge module's eight-pin regulator groups do not change this.
- **Absolute scale.** The result is proportional to the group's real VIO, taken as a nominal 3.3 V. For absolute work, calibrate the scale once against a meter.

## Timekeeping

- **The clock.** A Parallax P2 RTC Add-on Board (#64013) carries an NXP PCF8523 on P16 (SCL) and P17 (SDA), with a rechargeable backup cell.
- **UTC only.** The RTC holds UTC, so the Sun's computed position needs no time-zone handling.
- **Setting it.** A P2 program cannot be sent input during a headless run, so **tools/rtc_set_time.py** compiles the target time into the set-time program, starting from the next whole host second plus a measured lead. It then reads the clock back. On the development Mac it lands within about 0.1 s.
- **Battery backup has to be switched on.** The PCF8523 powers up with battery switch-over *disabled*. The driver enables it whenever it sets the time. This was verified with a board power cycle: the clock kept time and flagged the switch-over.
- **Accuracy.** The PCF8523 drifts on the order of a couple of seconds a day. One minute of clock error moves the computed Sun by about 0.25 degrees, so drift is far inside the accuracy budget. `tools/rtc_set_time.py --check` reports it.

## Logging and Power Loss

Capture sessions run for hours, outdoors, and can lose power.

- **Two separate builds.**
  - The **capture program** logs to the P2 Edge's on-board flash using the P2 FLASH Filesystem driver. It includes no microSD code, because flash and microSD share pins P58-P61.
  - A separate **copy-out program** uses the P2 Dual uSD FAT32 and FLASH FS driver to copy finished logs from flash to a microSD card. It stamps the SD files with RTC time.
  - Both drivers use the same on-flash format.
- **When data becomes safe.** The flash filesystem commits appended data only on `flush()` or `close()`. A power cut loses at most what was written since the last flush, and the next mount completes any half-finished block replacement. The capture program therefore flushes on a fixed interval.
- **Sampling never waits on storage.** A flush erases and rewrites a 4 KB block, so one cog samples on schedule into a hub RAM buffer while another cog writes the buffer to flash.
- **File layout.** Append-only CSV, a new file per session, and a header block recording firmware version, load resistor, sensor-to-pin assignment and sampling settings.
- **Capacity.** About 15.5 MB of flash (3,968 blocks of 4 KB beyond the boot area). At roughly one row per second that holds about a day of capture.
- **Free space.** Before the flash fills, the capture program must stop cleanly. A `close()` that finds no free block drops whatever was written since the last flush.

## Characterization Plan

The photodiodes are inexpensive, not brand-name parts, so before trusting nine of them we check that they behave consistently. The bench rig uses three test sockets (P0-P2) and one **reference sensor** (P3) fixed facing the Sun. Dividing each reading by the reference cancels passing clouds and the Sun's slow movement. It does not cancel changes in diffuse light.

| Test | Question it answers |
|---|---|
| Dark offset | What does the channel read with no light? |
| Gain match | Do the sensors agree when they see the same light? |
| Angular response | Does the response follow a cosine curve, or something else? |
| Linearity | Does the output scale with light, or compress in bright light? |
| Repeatability | Does it read the same on repeat runs and across days? |
| Temperature drift | Does it shift as it warms in the Sun? |

**Two tiers.**

- **Detailed, on three sensors:** dark offset; gain match with the sensors swapped between sockets, which separates a sensor's own gain from its socket; an angular sweep from -80 to +80 degrees in 10 degree steps; the same sweep again after rotating the sensor 90 degrees about its own axis.
- **Screening, on every candidate part** (nine plus spares): move each part through the sockets and record dark, 0 degree and about 60 degree readings. Each part's gain is calibrated out at 0 degrees, and the 60/0 ratio checks the shape of its response.

**Light source.** Use direct sunlight on a clear day near noon, with nothing reflective nearby. An indoor lamp checks the geometry only. BPW34 sensitivity varies with wavelength, and a mains-powered lamp flickers at 100 or 120 Hz.

**What to compare against.** Datasheets disagree on the BPW34's half-sensitivity angle: Vishay gives about ±65 degrees and ams-OSRAM about 60 degrees. A spread between parts is corrected in calibration.

**Acceptance.** A sensor passes if repeat runs agree within a few percent at each angle, and its angular response is smooth and similar to the others. Gain mismatch is calibrated out. A sensor that does not repeat, drifts, or responds asymmetrically is rejected.

**Calibration output.** A smooth curve fitted per sensor, stored as a small lookup table. The raw logs are kept so curves can be refit later.

## Clock and Toolchain

| Setting | Value |
|---|---|
| P2 system clock | 320 MHz in every program (the clock the flash filesystem driver is tested at) |
| Compiler | pnut-ts, always with `-d`; all output goes through `debug()` |
| Terminal | pnut-term-ts, headless, with an end marker |
| Firmware version | recorded once, in **src/sun_version.spin2** |

**NOTE:** *P2AN001 validated the ADC method at 200 MHz. These programs run it at 320 MHz, so the first hardware runs also confirm the method at this clock.*

### [Copyright](../copyright) | [License](../LICENSE)

[maintenance-shield]: https://img.shields.io/badge/maintainer-Iron%20Sheep%20Productions-blue.svg
[license-shield]: https://img.shields.io/badge/License-MIT-yellow.svg
