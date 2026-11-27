#!/usr/bin/env python3
"""Analyze bench characterization sessions recorded by tools/bench_run.py.

    tools/bench_analyze.py data/<session> [data/<session> ...] [--dark data/<dark session>]

Every reading is first corrected by the dark offset of the PIN it was read on (the ADC offset
belongs to the pin, not the sensor), when a dark session is given. Each test channel is then
divided by the reference channel sample by sample, which cancels passing clouds and the Sun's
slow movement. What is reported depends on the test:

  dark    the offset of every channel (pin): mean and spread
  gain    each sensor's gain and each socket's factor, from ratio = sensor gain x socket factor
          over the three rotations; a large residual means the model does not fit
  sweep   each sensor's response at each angle, normalized to 0 degrees, against cos(angle);
          the half-sensitivity angle on each side; the +/- symmetry at each angle
  screen  each part's gain at 0 degrees and its 60/0 ratio (cos 60 = 0.5) against the batch
  custom  per-channel statistics only

Several sessions of the same test are also compared with each other (repeatability).

Writes, into the first session's folder: analysis.txt (this report), analysis_steps.csv (every
step and channel), and for gain, sweep and screen a CSV of that test's table.
"""

import argparse
import csv
import json
import math
import pathlib
import statistics
import sys

from bench_log import read_bench_log

SOCKET_NAMES = {0: "A", 1: "B", 2: "C", 3: "REF"}
TEST_SOCKETS = ("A", "B", "C")
HALF_RESPONSE = 0.5                     # the half-sensitivity level
SCREEN_ANGLE = 60                       # the screening angle, where cos = 0.5


class AnalysisError(Exception):
    """A session cannot be analyzed as asked (missing steps, wrong test, no logs)."""


# ---- loading -----------------------------------------------------------------------------------

def load_session(folder: pathlib.Path):
    session_file = folder / "session.json"
    if not session_file.exists():
        raise AnalysisError(f"{folder}: no session.json (not a bench_run.py session)")
    session = json.loads(session_file.read_text())
    steps, skipped = [], []
    for step_file in sorted(folder.glob("step_*.json")):
        record = json.loads(step_file.read_text())
        log_file = step_file.with_suffix(".log")
        if not log_file.exists():
            skipped.append(f"step {record['step']}: no log ({'dry run' if record.get('dry_run') else 'missing'})")
            continue
        steps.append((record, read_bench_log(log_file)))
    if not steps:
        raise AnalysisError(f"{folder}: no step has a log to analyze")
    return session, steps, skipped


# ---- per-step statistics -----------------------------------------------------------------------

def spread(values):
    return statistics.stdev(values) if len(values) > 1 else 0.0


def step_stats(record, run, dark_by_pin, min_ref_uv, warnings, label):
    """Per channel: corrected microvolt statistics and, for test channels, the ratio to the reference."""
    ref_index = run.reference_index
    pins = {index: channel.pin for index, channel in run.channels.items()}
    if any(sample.osc_stopped for sample in run.samples):
        warnings.append(f"{label}: the RTC reported its oscillator had stopped; this step's times are suspect")
    if run.bad_lines:
        warnings.append(f"{label}: {run.bad_lines} unreadable log line(s) were skipped")
    for error in run.errors:
        warnings.append(f"{label}: the board reported: {error}")
    logged_ohms = run.header.get("load_ohms")
    if logged_ohms and int(logged_ohms) != record["load_ohms"]:
        warnings.append(f"{label}: the log says load_ohms={logged_ohms} but the step record says {record['load_ohms']}")

    def corrected(sample, index):
        return sample.microvolts[index] - dark_by_pin.get(pins[index], 0.0)

    stats = {}
    low_ref = 0
    for index in sorted(run.channels):
        volts = [corrected(s, index) for s in run.samples if index in s.microvolts]
        entry = {"n": len(volts), "mean_uv": statistics.fmean(volts) if volts else float("nan"),
                 "std_uv": spread(volts), "ratio_mean": None, "ratio_std": None}
        if ref_index is not None and index != ref_index:
            ratios = []
            for sample in run.samples:
                if index in sample.microvolts and ref_index in sample.microvolts:
                    ref_uv = corrected(sample, ref_index)
                    if ref_uv >= min_ref_uv:
                        ratios.append(corrected(sample, index) / ref_uv)
                    else:
                        low_ref += 1
            if ratios:
                entry["ratio_mean"] = statistics.fmean(ratios)
                entry["ratio_std"] = spread(ratios)
        stats[index] = entry
    if low_ref and record["test"] != "dark":
        warnings.append(f"{label}: {low_ref} reading(s) had the reference below {min_ref_uv} uV and were left out of ratios")
    return stats


# ---- per-test analyses ---------------------------------------------------------------------------

def analyze_dark(steps_stats):
    lines = ["Dark offset per channel (this is the pin's offset; subtract it on the same pin):",
             f"  {'socket':<7}{'pin':>4}{'mean uV':>12}{'spread uV':>12}{'n':>6}"]
    for record, run, stats in steps_stats:
        for index, entry in stats.items():
            lines.append(f"  {SOCKET_NAMES.get(index, index):<7}{run.channels[index].pin:>4}"
                         f"{entry['mean_uv']:>12.0f}{entry['std_uv']:>12.0f}{entry['n']:>6}")
    return lines, []


def analyze_gain(steps_stats):
    table = {}                          # (sensor_id, socket) -> ratio
    for record, run, stats in steps_stats:
        for index in (0, 1, 2):
            if stats[index]["ratio_mean"] is not None:
                table[(record["sensors"][SOCKET_NAMES[index]], SOCKET_NAMES[index])] = stats[index]["ratio_mean"]
    sensors = sorted({sensor for sensor, _ in table})
    sockets = [socket for socket in TEST_SOCKETS if any(key[1] == socket for key in table)]
    if not table:
        raise AnalysisError("gain: no ratios to the reference (is the reference lit?)")

    def geomean(values):
        return math.exp(statistics.fmean(math.log(value) for value in values))

    sensor_gain = {s: geomean([table[(s, k)] for k in sockets if (s, k) in table]) for s in sensors}
    raw_socket = {k: geomean([table[(s, k)] / sensor_gain[s] for s in sensors if (s, k) in table]) for k in sockets}
    socket_norm = geomean(raw_socket.values())
    socket_factor = {k: raw_socket[k] / socket_norm for k in sockets}
    gain_norm = geomean(sensor_gain.values())
    residuals = [abs(table[(s, k)] / (sensor_gain[s] * socket_factor[k] * socket_norm) - 1) for (s, k) in table]

    lines = ["Gain match (ratio to the reference = sensor gain x socket factor):",
             f"  {'sensor':<8}{'gain vs batch':>14}" + "".join(f"{'in ' + k:>10}" for k in sockets)]
    rows = []
    for s in sensors:
        relative = sensor_gain[s] / gain_norm - 1
        cells = "".join(f"{table[(s, k)]:>10.4f}" if (s, k) in table else f"{'-':>10}" for k in sockets)
        lines.append(f"  {s:<8}{relative * 100:>13.2f}%{cells}")
        rows.append({"sensor_id": s, "gain_vs_batch_pct": round(relative * 100, 3),
                     **{f"ratio_socket_{k}": table.get((s, k)) for k in sockets}})
    lines.append("  socket factors: " + ", ".join(f"{k} {(socket_factor[k] - 1) * 100:+.2f}%" for k in sockets))
    lines.append(f"  model fit: largest residual {max(residuals) * 100:.2f}%"
                 + ("  (small: the gain is the sensor's, not the socket's)" if max(residuals) < 0.01 else
                    "  (large: something besides sensor and socket changed between steps)"))
    spread_pct = (max(sensor_gain.values()) / min(sensor_gain.values()) - 1) * 100
    lines.append(f"  sensor gain spread: {spread_pct:.2f}% (corrected in calibration; not a reason to reject)")
    return lines, rows


def sweep_table(steps_stats):
    """Return {angle: {sensor_id: ratio}} for the test channels."""
    by_angle = {}
    for record, run, stats in steps_stats:
        angle = record["angle_deg"]
        for index in (0, 1, 2):
            if stats[index]["ratio_mean"] is not None:
                by_angle.setdefault(angle, {})[record["sensors"][SOCKET_NAMES[index]]] = stats[index]["ratio_mean"]
    if 0 not in by_angle:
        raise AnalysisError("sweep: there is no 0 degree step to normalize to")
    return by_angle


def normalized_response(by_angle):
    zero = by_angle[0]
    return {angle: {s: ratio / zero[s] for s, ratio in sensors.items() if s in zero}
            for angle, sensors in by_angle.items()}


def half_angle(response, sensor, side):
    """Interpolated angle where the response first falls to 0.5, on one side (+1 or -1); None if it never does."""
    angles = sorted((a for a in response if a * side >= 0 and sensor in response[a]), key=abs)
    for inner, outer in zip(angles, angles[1:]):
        r_in, r_out = response[inner][sensor], response[outer][sensor]
        if r_in >= HALF_RESPONSE > r_out:
            return inner + (outer - inner) * (r_in - HALF_RESPONSE) / (r_in - r_out)
    return None


def analyze_sweep(steps_stats, symmetry_tol):
    response = normalized_response(sweep_table(steps_stats))
    angles = sorted(response)
    sensors = sorted({s for row in response.values() for s in row})
    lines = ["Angular response (normalized to 0 degrees) and its difference from cos(angle):",
             f"  {'angle':>6}{'cos':>8}" + "".join(f"{'sensor ' + str(s):>16}" for s in sensors)]
    rows = []
    for angle in angles:
        cosine = math.cos(math.radians(angle))
        cells = ""
        for s in sensors:
            value = response[angle].get(s)
            cells += f"{value:>8.3f} ({value - cosine:+.3f})" if value is not None else f"{'-':>16}"
            rows.append({"angle_deg": angle, "cos": round(cosine, 4), "sensor_id": s,
                         "response": None if value is None else round(value, 5),
                         "minus_cos": None if value is None else round(value - cosine, 5)})
        lines.append(f"  {angle:>6}{cosine:>8.3f}{cells}")

    flags = []
    lines.append("  half-sensitivity angle (response 0.5):")
    for s in sensors:
        plus, minus = half_angle(response, s, +1), half_angle(response, s, -1)
        fmt = lambda value: "not reached" if value is None else f"{value:+.1f} deg"
        lines.append(f"    sensor {s}: {fmt(minus)} / {fmt(plus)}")
    lines.append(f"  symmetry (|response(+a) - response(-a)|, tolerance {symmetry_tol}):")
    for s in sensors:
        worst = 0.0
        worst_angle = None
        for angle in angles:
            if angle > 0 and -angle in response and s in response[angle] and s in response[-angle]:
                diff = abs(response[angle][s] - response[-angle][s])
                if diff > worst:
                    worst, worst_angle = diff, angle
        verdict = "ok" if worst <= symmetry_tol else "ASYMMETRIC - a reason to reject"
        lines.append(f"    sensor {s}: worst {worst:.3f}" + (f" at +/-{worst_angle} deg" if worst_angle else "") + f"  {verdict}")
        if worst > symmetry_tol:
            flags.append(f"sensor {s} responds asymmetrically: {worst:.3f} at +/-{worst_angle} degrees")
    return lines, rows, flags


def analyze_screen(steps_stats, screen_tol):
    gains, shapes = {}, {}
    pending = {}
    for record, run, stats in steps_stats:
        for index in (0, 1, 2):
            ratio = stats[index]["ratio_mean"]
            if ratio is None:
                continue
            sensor = record["sensors"][SOCKET_NAMES[index]]
            if record["angle_deg"] == 0:
                pending[sensor] = ratio
                gains[sensor] = ratio
            elif record["angle_deg"] == SCREEN_ANGLE and sensor in pending:
                shapes[sensor] = ratio / pending[sensor]
    if not shapes:
        raise AnalysisError("screen: no part has both a 0 degree and a 60 degree step")
    median_shape = statistics.median(shapes.values())
    median_gain = statistics.median(gains.values())
    lines = [f"Screening (60/0 ratio; cos 60 = 0.5; batch median {median_shape:.3f}; tolerance {screen_tol}):",
             f"  {'sensor':<8}{'gain vs median':>16}{'60/0':>10}  verdict"]
    rows, flags = [], []
    for s in sorted(shapes):
        off = shapes[s] - median_shape
        verdict = "ok" if abs(off) <= screen_tol else "OUTLIER - response shape differs from the batch"
        if abs(off) > screen_tol:
            flags.append(f"sensor {s}: 60/0 ratio {shapes[s]:.3f} is {off:+.3f} from the batch median")
        lines.append(f"  {s:<8}{(gains[s] / median_gain - 1) * 100:>15.2f}%{shapes[s]:>10.3f}  {verdict}")
        rows.append({"sensor_id": s, "gain_vs_median_pct": round((gains[s] / median_gain - 1) * 100, 3),
                     "ratio_60_over_0": round(shapes[s], 5), "verdict": verdict})
    lines.append("  NOTE: a screening gain includes the factor of the socket it was read in; a gain test separates the two.")
    lines.append("        The 60/0 ratio does not depend on the socket.")
    return lines, rows, flags


def repeatability(sessions_stats, test, repeat_tol):
    """Compare sessions of the same test; returns report lines and flags."""
    if len(sessions_stats) < 2 or test not in ("sweep", "gain"):
        return [], []
    flags = []
    if test == "sweep":
        tables = [normalized_response(sweep_table(stats)) for stats in sessions_stats]
        lines = [f"Repeatability across {len(tables)} sweeps (largest difference in normalized response, tolerance {repeat_tol}):"]
        keys = sorted({(a, s) for t in tables for a in t for s in t[a]})
        worst = {}
        for angle, sensor in keys:
            values = [t[angle][sensor] for t in tables if angle in t and sensor in t[angle]]
            if len(values) > 1:
                diff = max(values) - min(values)
                if diff > worst.get(sensor, (0, None))[0]:
                    worst[sensor] = (diff, angle)
        for sensor, (diff, angle) in sorted(worst.items()):
            verdict = "ok" if diff <= repeat_tol else "DOES NOT REPEAT - a reason to reject"
            lines.append(f"  sensor {sensor}: {diff:.3f} at {angle:+d} deg  {verdict}")
            if diff > repeat_tol:
                flags.append(f"sensor {sensor} does not repeat: {diff:.3f} at {angle:+d} degrees")
        return lines, flags
    lines = ["Repeatability of gain across sessions is reported per session above; compare the gain columns."]
    return lines, flags


# ---- driver --------------------------------------------------------------------------------------

def dark_offsets(folder: pathlib.Path, min_ref_uv) -> dict:
    session, steps, _ = load_session(folder)
    if session["test"] != "dark":
        raise AnalysisError(f"{folder}: --dark needs a dark session, this one is '{session['test']}'")
    offsets = {}
    for record, run in steps:
        stats = step_stats(record, run, {}, min_ref_uv, [], "dark")
        for index, entry in stats.items():
            offsets[run.channels[index].pin] = entry["mean_uv"]
    return offsets


def write_csv(path: pathlib.Path, rows: list) -> None:
    if not rows:
        return
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sessions", nargs="+", type=pathlib.Path, help="session folder(s) from bench_run.py, all the same test")
    parser.add_argument("--dark", type=pathlib.Path, help="a dark session whose per-pin offsets are subtracted first")
    parser.add_argument("--min-ref-uv", type=float, default=5000, help="leave out samples whose reference reads below this (default 5000 uV)")
    parser.add_argument("--symmetry-tol", type=float, default=0.05, help="sweep: largest allowed |r(+a) - r(-a)| (default 0.05)")
    parser.add_argument("--repeat-tol", type=float, default=0.03, help="largest allowed run-to-run difference (default 0.03)")
    parser.add_argument("--screen-tol", type=float, default=0.05, help="screen: largest allowed 60/0 distance from the batch median (default 0.05)")
    args = parser.parse_args()

    try:
        dark_by_pin = dark_offsets(args.dark, args.min_ref_uv) if args.dark else {}
        loaded = [(folder, *load_session(folder)) for folder in args.sessions]
        tests = {session["test"] for _, session, _, _ in loaded}
        if len(tests) != 1:
            raise AnalysisError(f"sessions mix tests ({', '.join(sorted(tests))}); analyze one test at a time")
        test = tests.pop()

        report, warnings, flags, step_rows = [], [], [], []
        report.append(f"Bench analysis: {test} test, {len(loaded)} session(s)"
                      + (f", dark offsets from {args.dark.name}" if args.dark else ", no dark correction"))
        sessions_stats = []
        test_rows = []
        for folder, session, steps, skipped in loaded:
            report.append("")
            report.append(f"== {folder.name}  (firmware v{session.get('firmware_version')}, load {session.get('load_ohms')} ohm) ==")
            warnings.extend(f"{folder.name}: {note}" for note in skipped)
            stats_list = []
            for record, run in steps:
                label = f"{folder.name} step {record['step']}"
                stats = step_stats(record, run, dark_by_pin, args.min_ref_uv, warnings, label)
                stats_list.append((record, run, stats))
                for index, entry in stats.items():
                    step_rows.append({"session": folder.name, "step": record["step"], "angle_deg": record["angle_deg"],
                                      "socket": SOCKET_NAMES.get(index, index), "pin": run.channels[index].pin,
                                      "sensor_id": run.channels[index].sensor_id, "n": entry["n"],
                                      "mean_uv": round(entry["mean_uv"], 1), "std_uv": round(entry["std_uv"], 1),
                                      "ratio_to_ref": None if entry["ratio_mean"] is None else round(entry["ratio_mean"], 6),
                                      "ratio_std": None if entry["ratio_std"] is None else round(entry["ratio_std"], 6)})
            sessions_stats.append(stats_list)
            if test == "dark":
                lines, rows = analyze_dark(stats_list)
            elif test == "gain":
                lines, rows = analyze_gain(stats_list)
            elif test == "sweep":
                lines, rows, new_flags = analyze_sweep(stats_list, args.symmetry_tol)
                flags.extend(f"{folder.name}: {flag}" for flag in new_flags)
            elif test == "screen":
                lines, rows, new_flags = analyze_screen(stats_list, args.screen_tol)
                flags.extend(f"{folder.name}: {flag}" for flag in new_flags)
            else:
                lines, rows = ["Per-channel statistics are in analysis_steps.csv."], []
            report.extend(lines)
            test_rows.extend({"session": folder.name, **row} for row in rows)

        lines, new_flags = repeatability(sessions_stats, test, args.repeat_tol)
        if lines:
            report.append("")
            report.extend(lines)
        flags.extend(new_flags)
    except AnalysisError as err:
        sys.exit(f"bench_analyze: {err}")

    report.append("")
    report.append("Rejection flags:" + (" none" if not flags else ""))
    report.extend(f"  - {flag}" for flag in flags)
    if warnings:
        report.append("Warnings:")
        report.extend(f"  - {warning}" for warning in warnings)

    out_dir = loaded[0][0]
    text = "\n".join(report) + "\n"
    print(text, end="")
    (out_dir / "analysis.txt").write_text(text)
    write_csv(out_dir / "analysis_steps.csv", step_rows)
    if test in ("gain", "sweep", "screen"):
        write_csv(out_dir / f"analysis_{test}.csv", test_rows)
    print(f"\nwritten: {out_dir / 'analysis.txt'}, analysis_steps.csv"
          + (f", analysis_{test}.csv" if test in ("gain", "sweep", "screen") else ""))


if __name__ == "__main__":
    main()
