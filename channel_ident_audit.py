#!/usr/bin/env python3
"""Generate and verify an isolated-channel 5.1 calibration clip."""
import argparse
import array
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

RATE = 48000
SLOT = 2
DURATION = 12
LAYOUTS = {"5.1": ("FL", "FR", "FC", "LFE", "BL", "BR"),
           "5.1(side)": ("FL", "FR", "FC", "LFE", "SL", "SR")}


def run(args):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=60, check=True).stdout


def generate(path, layout):
    # Leave silence around every slot and keep LFE within its usual band.
    expressions = []
    for i, name in enumerate(LAYOUTS[layout]):
        f = 80 if name == "LFE" else 440
        expressions.append(
            f"0.125*sin(2*PI*{f}*t)*between(t\\,{i*SLOT+0.5}\\,{i*SLOT+1.5})")
    src = "aevalsrc=" + "|".join(expressions) + f":s={RATE}:d={DURATION}:c={layout}"
    dest = Path(path)
    # Generate to a private sibling directory and link only on success.
    # A hard link fails if the target already exists; never replace a reference.
    if dest.exists():
        raise FileExistsError("reference already exists")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / "reference.wav"
        run(["ffmpeg", "-v", "error", "-nostdin", "-n", "-f", "lavfi",
             "-i", src, "-c:a", "pcm_s24le", str(staged)])
        os.link(staged, dest)


def audit(path, layout, stream, floor_db, isolation_db):
    info = json.loads(run(["ffprobe", "-v", "error", "-select_streams",
                           f"a:{stream}", "-show_entries", "stream=channels,channel_layout",
                           "-of", "json", path]))
    streams = info.get("streams", [])
    if len(streams) != 1:
        raise ValueError("selected audio stream not found")
    actual = streams[0].get("channel_layout", "unknown")
    result = {"expected_layout": layout, "decoded_layout": actual, "audio_stream": stream,
              "decoded_channels": streams[0].get("channels"),
              "floor_dbfs": floor_db, "isolation_db": isolation_db,
              "rows": [], "pass": False}
    if actual != layout or streams[0].get("channels") != 6:
        result["reason"] = "missing or different decoded channel layout"
        return result
    raw = run(["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-map", f"0:a:{stream}",
               "-vn", "-sn", "-dn", "-t", str(DURATION), "-ar", str(RATE),
               "-c:a", "pcm_f32le", "-f", "f32le", "-"])
    if len(raw) != DURATION * RATE * 6 * 4:
        result["reason"] = "clip must contain the full first 12 seconds of audio"
        return result
    samples = array.array("f")
    samples.frombytes(raw)
    if sys.byteorder != "little":
        samples.byteswap()
    if any(not math.isfinite(x) for x in samples):
        raise ValueError("non-finite decoded sample")
    names = LAYOUTS[layout]
    floor = 10 ** (floor_db / 20)
    ratio = 10 ** (-isolation_db / 20)
    for i, expected in enumerate(names):
        # Inspect only the middle 0.4s, avoiding codec transitions and boundaries.
        first = int((i*SLOT + 0.8) * RATE)
        last = int((i*SLOT + 1.2) * RATE)
        chunk = samples[first*6:last*6]
        rms = [math.sqrt(math.fsum(x*x for x in chunk[j::6]) / (last-first))
               for j in range(6)]
        best = max(range(6), key=rms.__getitem__)
        target = rms[i]
        leakage = max(rms[j] for j in range(6) if j != i)
        ok = target >= floor and leakage <= target * ratio
        db = lambda x: round(20*math.log10(x), 2) if x > 0 else None
        result["rows"].append({"expected": expected,
                               "strongest": names[best] if rms[best] >= floor else None,
                               "rms_dbfs": {k: db(x) for k,x in zip(names,rms)},
                               "pass": ok})
    result["pass"] = all(r["pass"] for r in result["rows"])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("generate", help="create a new 12-second PCM WAV")
    create.add_argument("path")
    check = sub.add_parser("audit", help="check a routed/exported copy")
    check.add_argument("path")
    for command in (create, check):
        command.add_argument("--layout", choices=LAYOUTS, required=True)
    check.add_argument("--audio-stream", type=int, default=0)
    check.add_argument("--floor-dbfs", type=float, default=-30)
    check.add_argument("--isolation-db", type=float, default=20)
    args = parser.parse_args()
    try:
        if args.command == "generate":
            if not args.path.lower().endswith(".wav"):
                raise ValueError("reference output must be a WAV file")
            generate(args.path, args.layout)
            return 0
        if args.audio_stream < 0 or not -120 <= args.floor_dbfs <= 0 or not 0 < args.isolation_db <= 120:
            raise ValueError("invalid stream, floor, or isolation threshold")
        report = audit(args.path, args.layout, args.audio_stream,
                       args.floor_dbfs, args.isolation_db)
        print(json.dumps(report, indent=2, allow_nan=False))
        return 0 if report["pass"] else 1
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
