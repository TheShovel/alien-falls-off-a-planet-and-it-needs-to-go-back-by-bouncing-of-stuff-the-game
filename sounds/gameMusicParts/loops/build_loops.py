#!/usr/bin/env python3
"""Bar-aligned seamless loop builder.

All sources render the same 16-bar section at ~139.9 BPM. The renders differ
only in how much reverb tail they carry past the bar-16 loop point, and the
1-bar source (untitleeed) carries a little encoder padding at each end.

So the shared loop length L is built from the bar grid instead of from "the
longest file":

  * untitleeed is one 4-bar phrase; its content is trimmed of leading/trailing
    padding and tiled 4 times, so it fills L exactly - no gap, no cut, no drift.
  * L = 4 * that cycle = 16 bars. Every other render is longer than L, so its
    tail (audio past the loop point) is FOLDED back onto the start, which is
    what a real 16-bar repeat sounds like: the reverb keeps ringing.

Output: lossless FLAC masters + 320 kbps CBR MP3, and a mixdown of all of them
at the same length (fixed gain only, no limiter).
"""
import array, math, os, subprocess, tempfile

SR = 44100
SRC = ["daHornet_2.wav", "GMS_2.wav", "PoiZone_2.wav", "Whistle_2.wav", "untitleeed.mp3"]
OUT = "loops"
TEMPO = 140.0         # BPM of the source project (~140.0 measured from the renders)
BARS = 16             # loop length in 4/4 bars
FADE = 0.010          # loop-point fade, seconds
PEAK_TARGET = -1.0    # dBFS for the mixdown
LEAD_GATE = -60.0     # dBFS: padding quieter than this at the very start is trimmed
TAIL_GATE = -70.0     # dBFS: ditto at the very end

os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def decode(path):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-f", "s16le", "-ac", "2", "-ar", str(SR), "-"],
        capture_output=True, check=True).stdout
    a = array.array("h")
    a.frombytes(raw)
    return a


def clip(v):
    return -32768 if v < -32768 else (32767 if v > 32767 else v)


def window_db(a, i, win=44):
    """RMS of one 1 ms window starting at frame i (interleaved stereo)."""
    seg = a[i * 2:i * 2 + win * 2]
    if not seg:
        return -120.0
    m = sum(v * v for v in seg) / len(seg)
    return 20 * math.log10(math.sqrt(m) / 32768) if m > 0 else -120.0


def content_bounds(a):
    """First/last frame whose 1 ms window is above the gate (padding trimmed)."""
    n = len(a) // 2
    start = 0
    for i in range(0, n - 44, 44):
        if window_db(a, i) > LEAD_GATE:
            start = i
            break
    end = n
    for i in range(n - 44, 0, -44):
        if window_db(a, i) > TAIL_GATE:
            end = i + 44
            break
    return start, end


sources = [(os.path.splitext(os.path.basename(p))[0], decode(p)) for p in SRC]

# Snap everything to the musical grid so nothing slides: bar length in frames is
# exact, L is a whole number of bars, and the sub-bar source tiles it exactly.
BAR = SR * 60.0 / TEMPO * 4      # 4/4 bar
L = int(round(BAR * BARS))
sub = min(sources, key=lambda s: len(s[1]))
sub_c0, sub_c1 = content_bounds(sub[1])
cycle_frames = L // round(L / (len(sub[1][sub_c0 * 2:sub_c1 * 2]) // 2))
N = L // cycle_frames
cycle = sub[1][sub_c0 * 2:sub_c0 * 2 + cycle_frames * 2]
if len(cycle) < cycle_frames * 2:
    cycle.extend(bytes(cycle_frames * 2 - len(cycle)))
print(f"grid: {BAR:.2f} frames/bar @ {TEMPO:g} BPM -> L = {L} frames = {L / SR:.6f}s "
      f"({BARS} bars); untitleeed cycle {cycle_frames} frames x {N}")

os.makedirs(f"{OUT}/flac", exist_ok=True)
built = []

for name, src in sources:
    n = len(src) // 2
    if name == sub[0]:
        out = array.array("h", cycle) * N
        note = f"{N} full cycles tiled (padding trimmed: -{sub_c0 / SR * 1000:.1f}ms/+"
        note += f"{(n - sub_c1) / SR * 1000:.1f}ms)"
    elif n > L:
        out = array.array("h", src[:L * 2])
        for j in range((n - L) * 2):
            out[j] = clip(out[j] + src[(L * 2) + j])
        note = f"tail folded to start: {(n - L) / SR:.3f}s"
    else:
        out = array.array("h", src) + array.array("h", bytes((L - n) * 4))
        note = f"padded {(L - n) / SR:.3f}s"
    # Loop-point fade so the wrap itself cannot click.
    F = int(FADE * SR)
    for i in range(F):
        g = 0.5 + 0.5 * math.cos(math.pi * (i / (F - 1))) if F > 1 else 0.0
        k = (L - F + i) * 2
        out[k] = int(out[k] * g)
        out[k + 1] = int(out[k + 1] * g)
    built.append((name, out))
    print(f"  {name:12s} {n / SR:8.4f}s -> {note}")

# Mixdown: plain sum, then one fixed gain to PEAK_TARGET (no dynamics processing).
total = array.array("h", bytes(L * 4))
for _, a in built:
    for i, v in enumerate(a):
        total[i] = clip(total[i] + v)
peak = max(abs(v) for v in total) or 1
gain = (32767.0 * 10 ** (PEAK_TARGET / 20.0)) / peak
for i, v in enumerate(total):
    total[i] = int(v * gain)
print(f"mixdown raw peak {20 * math.log10(peak / 32768):.2f} dBFS, fixed gain "
      f"{20 * math.log10(gain):+.2f} dB -> {PEAK_TARGET} dBFS")


def encode(samples, flac_path, mp3_path):
    tmp = tempfile.NamedTemporaryFile(suffix=".s16", delete=False, dir=OUT)
    try:
        tmp.write(samples.tobytes())
        tmp.close()
        for path, args in (
            (flac_path, ["-c:a", "flac", "-compression_level", "12", "-sample_fmt", "s16"]),
            (mp3_path, ["-c:a", "libmp3lame", "-b:a", "320k"]),
        ):
            subprocess.run(
                ["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", str(SR), "-ac", "2",
                 "-i", tmp.name, *args, "-map_metadata", "-1", path], check=True)
    finally:
        os.unlink(tmp.name)


for name, samples in built + [("mixdown", total)]:
    encode(samples, f"{OUT}/flac/{name}.flac", f"{OUT}/{name}.mp3")

print("\n--- results ---")
for name, _ in built + [("mixdown", None)]:
    for path in (f"{OUT}/flac/{name}.flac", f"{OUT}/{name}.mp3"):
        d = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                            "-of", "csv=p=0", path], capture_output=True, text=True).stdout.strip()
        print(f"  {path:30s} {float(d):8.4f}s  {os.path.getsize(path) / 1024:7.0f} KB")
