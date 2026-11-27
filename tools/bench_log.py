#!/usr/bin/env python3
"""Parse the log of one src/sun_bench.spin2 run into Python objects.

sun_bench prints, through debug() (which groups digits with "_", so "2_026"):
    BENCH_HDR version=V clkfreq=F load_ohms=R samples=S period_ms=P rows=N
    BENCH_CHANNEL index,pin,sensor_id,role
    BENCH_ROW row,year,month,day,hour,minute,second,elapsed_ms,osc_stopped
    BENCH_CH row,index,microvolts,gio,vio,pin

pnut-term-ts prefixes each logged line with a timestamp and the cog ("[...] Cog0  "); the parser
finds the BENCH_ keyword wherever it starts. Lines it cannot read are counted, never guessed at.

    from bench_log import read_bench_log
    run = read_bench_log(path)
    run.channels[0].sensor_id, run.samples[0].microvolts[3], run.bad_lines
"""

import dataclasses
import datetime as dt
import pathlib
import re

KEYWORD_RE = re.compile(r"\b(BENCH_HDR|BENCH_CHANNEL|BENCH_ROW|BENCH_CH|BENCH_ERROR)\b\s*(.*)$")
HDR_FIELD_RE = re.compile(r"(\w+)=([\w.]+)")

ROW_FIELDS = 9                          # row, y, mo, d, h, mi, s, elapsed_ms, osc_stopped
CH_FIELDS = 6                           # row, index, microvolts, gio, vio, pin
CHANNEL_FIELDS = 4                      # index, pin, sensor_id, role


@dataclasses.dataclass
class Channel:
    index: int
    pin: int
    sensor_id: int
    role: str                           # "test" or "reference"


@dataclasses.dataclass
class Sample:
    row: int
    utc: dt.datetime
    elapsed_ms: int
    osc_stopped: bool
    microvolts: dict = dataclasses.field(default_factory=dict)   # channel index -> uV
    gio: dict = dataclasses.field(default_factory=dict)
    vio: dict = dataclasses.field(default_factory=dict)
    pin: dict = dataclasses.field(default_factory=dict)


@dataclasses.dataclass
class BenchRun:
    header: dict
    channels: dict                      # channel index -> Channel
    samples: list                       # Sample, in row order
    errors: list                        # BENCH_ERROR texts
    bad_lines: int                      # BENCH_ lines that could not be read

    @property
    def reference_index(self):
        for channel in self.channels.values():
            if channel.role == "reference":
                return channel.index
        return None


def _numbers(text: str) -> list:
    return [int(part.replace("_", "")) for part in text.split(",")]


def read_bench_log(path: pathlib.Path) -> BenchRun:
    header, channels, errors = {}, {}, []
    rows = {}
    bad = 0
    for line in pathlib.Path(path).read_text(errors="replace").splitlines():
        found = KEYWORD_RE.search(line)
        if not found:
            continue
        keyword, rest = found.group(1), found.group(2).strip()
        try:
            if keyword == "BENCH_HDR":
                header = {key: value.replace("_", "") for key, value in HDR_FIELD_RE.findall(rest)}
            elif keyword == "BENCH_CHANNEL":
                parts = rest.split(",")
                if len(parts) != CHANNEL_FIELDS:
                    raise ValueError(line)
                index, pin, sensor_id = (int(part.replace("_", "")) for part in parts[:3])
                channels[index] = Channel(index, pin, sensor_id, parts[3].strip())
            elif keyword == "BENCH_ROW":
                values = _numbers(rest)
                if len(values) != ROW_FIELDS:
                    raise ValueError(line)
                row, year, month, day, hour, minute, second, elapsed_ms, osc = values
                utc = dt.datetime(year, month, day, hour, minute, second, tzinfo=dt.timezone.utc)
                rows[row] = Sample(row, utc, elapsed_ms, osc == 1)
            elif keyword == "BENCH_CH":
                values = _numbers(rest)
                if len(values) != CH_FIELDS or values[0] not in rows:
                    raise ValueError(line)
                row, index, microvolts, gio, vio, pin_reading = values
                sample = rows[row]
                sample.microvolts[index] = microvolts
                sample.gio[index] = gio
                sample.vio[index] = vio
                sample.pin[index] = pin_reading
            else:
                errors.append(rest)
        except ValueError:
            bad += 1
    return BenchRun(header, channels, [rows[key] for key in sorted(rows)], errors, bad)


if __name__ == "__main__":
    import sys
    for log_path in sys.argv[1:]:
        run = read_bench_log(pathlib.Path(log_path))
        print(f"{log_path}: {len(run.samples)} samples, {len(run.channels)} channels, "
              f"{run.bad_lines} unreadable line(s), {len(run.errors)} error(s)")
