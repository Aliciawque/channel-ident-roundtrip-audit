# Channel Ident Roundtrip Audit

An offline, file-based check for a **known 5.1 calibration clip** that has
been routed through an editing/export pipeline. Generate a short multichannel
WAV, route it through the same channel configuration as your intended master,
export a test copy, and verify its decoded channel order and isolation.

An apparently correct channel-layout tag cannot prove that the intended
samples reached the intended channels. For example, this checker detects a
front-left/center swap even though the resulting file still reports 5.1.

## Requirements and usage

Python 3.10+ (standard library), FFmpeg and ffprobe on PATH. Reference creation
requires a writable filesystem supporting hard links. No packages or network
access are used by the checker. Use a new WAV filename; existing files are not
overwritten.

```sh
python3 channel_ident_audit.py generate ident.wav --layout 5.1
# Send ident.wav through a short calibration-only export with the intended routing.
# Keep the exact audio start, full 12-second duration and all six channels.
python3 channel_ident_audit.py audit exported.m4a --layout 5.1
```

For a reproducible command-line round trip:

```sh
ffmpeg -n -i ident.wav -c:a aac -b:a 384k calibrated.m4a
python3 channel_ident_audit.py audit calibrated.m4a --layout 5.1
ffmpeg -n -i ident.wav -af 'pan=5.1|c0=c2|c1=c1|c2=c0|c3=c3|c4=c4|c5=c5' swapped.wav
python3 channel_ident_audit.py audit swapped.wav --layout 5.1
```

The last command should return 1, with FL and FC appearing as each other's
strongest channel in their respective slots. This is not an audio repair tool.

## Contract

Five full-range channels carry a 440 Hz test tone in separate 2-second slots;
the LFE slot uses 80 Hz. Peak amplitude is 0.125. Tones are active only from
0.5 to 1.5 seconds within their assigned slot. This is our own simple
calibration sequence, not an EBU/BLITS/GLITS reference.

Select `5.1` (FL, FR, FC, LFE, BL, BR) or `5.1(side)` (FL, FR, FC, LFE,
SL, SR). Both the explicitly reported decoder layout and the count must
match. Unknown layouts are rejected instead of guessing.

Audio stream indices are zero-based among audio streams (`--audio-stream 0`
by default). The selected stream is decoded to 48 kHz, 32-bit floating-point
interleaved PCM without requesting a channel remap or downmix. Exactly the
first 12 seconds must be available. Within each slot, only the central
0.4 seconds (0.8–1.2) are measured.

The expected channel must reach the configurable RMS floor (default
`--floor-dbfs -30`), while every other channel must be at least the requested
isolation (default `--isolation-db 20`) below it. The JSON report shows the
expected and strongest decoded positions and all six RMS levels per slot.
Exact zero is represented as JSON null, not negative infinity. A strongest
channel below the floor is reported as null. Thresholds are workflow checks,
not regulatory or mastering specifications.

Exit 0: calibration passes; 1: layout, duration or slot contract fails;
2: invalid input, missing stream, command/decoder error, or unsupported data.

## Boundaries

This verifies only this generated ident after a corresponding calibration
export. It does not recognize arbitrary programme material, guarantee actual
master routing, inspect player/speaker mappings, certify broadcast compliance,
test audio polarity, identify frequency content, or validate silence outside
the measured windows. It is not suitable for time-stretched, shifted or
rearranged calibration clips. Deliberate mixing, gain changes and lossy
compression can affect the isolation/floor thresholds. A passing calibration
cannot establish playback behavior on a different decoder or device. The
audit never modifies the input. Do not include the ident clip in a deliverable
unless expressly required.

This differs from ordinary playback-oriented identification tones by reporting
a machine-checkable matrix from the decoded file, and differs from blind
layout inference because it requires the known calibration sequence. Other
audio analysis tools and established channel idents remain useful.

## Motivation and references

- [Example of reported channel swap after Resolve export](https://www.reddit.com/r/davinciresolve/comments/mb38x8/)
- [Example of reported export routing differing from timeline playback](https://www.reddit.com/r/davinciresolve/comments/1igdbr0/)
- [FFmpeg channel layout syntax](https://ffmpeg.org/ffmpeg-utils.html)
- [FFmpeg channelmap and pan filters](https://ffmpeg.org/ffmpeg-filters.html)
- [BLITS channel identification background](https://github.com/oyvindln/vhs-decode/wiki/BLITS-Test-Tone)

These reports motivate the check, but do not establish any specific NLE defect.
No endorsement or affiliation is implied.

## Tests

```sh
python3 -m unittest -v
```

Native FFmpeg tests generate and verify a PCM WAV, an AAC round trip, a
same-layout FL/FC swap, cross-channel leakage and a muted LFE, a stereo
downmix, a truncated export, a side-layout reference, a header-only relabeling with unchanged PCM, and invalid stream or
threshold inputs. The reference generation test also checks no overwrite.
Verified with FFmpeg/ffprobe 7.1.6 and Python 3.12.16 on Linux. Resolve,
Premiere, playback devices, macOS and Windows have not been tested.

MIT licensed.
