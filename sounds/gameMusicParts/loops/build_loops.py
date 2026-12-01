#!/usr/bin/env python3
"""Bar-aligned seamless loop builder.

All sources render the same 16-bar section at ~140 BPM. The renders differ
only in how much reverb tail they carry past the bar-16 loop point, and the
4-bar source (untitleeed) carries a little encoder padding at each end.

FLEX enters a bar and a half in (its onsets sit on the same 140 BPM beat grid,
so that lead silence is arrangement, not an offset) and is handled exactly like
the rest: cut to the unit length, tail folded.

So the shared loop length is built from the bar grid instead of from "the
longest file":

  * untitleeed is one 4-bar phrase; its content is trimmed of leading/trailing
    padding and tiled, so it fills the unit exactly - no gap, no cut, no drift.
  * the unit is 16 bars. Every other render is longer than the unit, so its
    tail (audio past the loop point) is FOLDED back onto the start, which is
    what a real repeat sounds like: the reverb keeps ringing.
  * the delivered loop is REPEATS copies of that unit, so it runs ~1:50 with a
    single loop point per pass instead of one every 27 s.

There is deliberately NO fade at the loop point: the tail fold already makes
the last sample flow into the first the way the arrangement does, so a fade
would only punch an audible hole once per loop - the one thing that makes a
repeat noticeable.

Output: lossless FLAC masters plus Ogg Vorbis for the game - Vorbis decodes
sample-exact with no gapless tag, so it loops cleanly in every engine (Opus was
tested and dropped: it measured worse here and came out bigger). One fixed gain
for the whole set, sized so the mixdown peaks at PEAK_TARGET - no limiter, no
compression.
"""
import array, math, os, subprocess, tempfile

SR = 44100
SRC = ["daHornet_2.wav", "GMS_2.wav", "PoiZone_2.wav", "Whistle_2.wav",
       "FLEX_4.wav", "untitleeed.mp3"]
OUT = "loops"
TEMPO = 140.0         # BPM of the source project (~140.0 measured from the renders)
BARS = 16             # one pass of the arrangement, in 4/4 bars
REPEATS = 4           # delivered loop = REPEATS passes = 64 bars = 1:49.7
PEAK_TARGET = -6.0    # dBFS for the mixdown; every stem gets the same cut
VORBIS_Q = 5          # libvorbis -q:a scale, 0..10 (~142 kbps stereo here)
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
# exact, the unit is a whole number of bars, and the sub-bar source tiles it.
BAR = SR * 60.0 / TEMPO * 4      # 4/4 bar = 75,600 frames
L = int(round(BAR * BARS))       # one pass = 1,209,600 frames
LONG = L * REPEATS               # delivered loop = 4,838,400 frames
sub = min(sources, key=lambda s: len(s[1]))
sub_c0, sub_c1 = content_bounds(sub[1])
cycle_frames = L // round(L / (len(sub[1][sub_c0 * 2:sub_c1 * 2]) // 2))
N = L // cycle_frames
cycle = sub[1][sub_c0 * 2:sub_c0 * 2 + cycle_frames * 2]
if len(cycle) < cycle_frames * 2:
    cycle.extend(bytes(cycle_frames * 2 - len(cycle)))
print(f"grid: {BAR:.0f} frames/bar @ {TEMPO:g} BPM -> pass = {L} frames = {L / SR:.6f}s "
      f"({BARS} bars); untitleeed cycle {cycle_frames} frames x {N}")
print(f"delivered loop: {REPEATS} passes = {LONG} frames = {LONG / SR:.6f}s "
      f"({BARS * REPEATS} bars)")

os.makedirs(f"{OUT}/flac", exist_ok=True)
os.makedirs(f"{OUT}/ogg", exist_ok=True)
built = []

for name, src in sources:
    n = len(src) // 2
    if name == sub[0]:
        out = array.array("h", cycle) * N
        note = f"{N} full cycles tiled (padding trimmed: -{sub_c0 / SR * 1000:.1f}ms/+" \
               f"{(n - sub_c1) / SR * 1000:.1f}ms)"
    elif n > L:
        out = array.array("h", src[:L * 2])
        for j in range((n - L) * 2):
            out[j] = clip(out[j] + src[(L * 2) + j])
        note = f"tail folded to start: {(n - L) / SR:.3f}s"
    else:
        out = array.array("h", src) + array.array("h", bytes((L - n) * 4))
        note = f"padded {(L - n) / SR:.3f}s"
    built.append((name, out))
    print(f"  {name:12s} {n / SR:8.4f}s -> {note}")

# Level: one fixed gain for the whole set, sized so the mixdown peaks at
# PEAK_TARGET (no dynamics processing - that was reading as "compressed").
# The sum is accumulated at 32-bit so nothing clips before the gain is applied.
# Everything is a verbatim repeat, so doing this on one pass is exact.
wide = array.array("i", bytes(L * 8))
for _, a in built:
    for i, v in enumerate(a):
        wide[i] += v
raw_peak = max(abs(v) for v in wide) or 1
gain = (32767.0 * 10 ** (PEAK_TARGET / 20.0)) / raw_peak
for _, a in built:
    for i, v in enumerate(a):
        a[i] = clip(int(round(v * gain)))
mix = array.array("h", bytes(L * 4))
for _, a in built:
    for i, v in enumerate(a):
        mix[i] = clip(mix[i] + v)
mix_peak = max(abs(v) for v in mix) or 1
print(f"mixdown raw peak {20 * math.log10(raw_peak / 32768):.2f} dBFS, "
      f"gain {20 * math.log10(gain):+.2f} dB on every stem -> mixdown "
      f"{20 * math.log10(mix_peak / 32768):.2f} dBFS")


def encode(samples, name):
    """Write the tiled loop out in every deliverable format."""
    long_samples = samples * REPEATS
    tmp = tempfile.NamedTemporaryFile(suffix=".s16", delete=False, dir=OUT)
    try:
        tmp.write(long_samples.tobytes())
        tmp.close()
        jobs = (
            (f"{OUT}/flac/{name}.flac",
             ["-c:a", "flac", "-compression_level", "12", "-sample_fmt", "s16"]),
            (f"{OUT}/ogg/{name}.ogg",
             ["-c:a", "libvorbis", "-q:a", str(VORBIS_Q)]),
        )
        for path, args in jobs:
            subprocess.run(
                ["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", str(SR), "-ac", "2",
                 "-i", tmp.name, *args, "-map_metadata", "-1", path], check=True)
    finally:
        os.unlink(tmp.name)


for name, samples in built + [("mixdown", mix)]:
    encode(samples, name)

print("\n--- results ---")
for name, _ in built + [("mixdown", None)]:
    row = []
    for sub_dir, ext in (("flac", "flac"), ("ogg", "ogg")):
        path = f"{OUT}/{sub_dir}/{name}.{ext}"
        d = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                            "-of", "csv=p=0", path], capture_output=True, text=True).stdout.strip()
        row.append(f"{float(d):7.3f}s {os.path.getsize(path) / 1024:7.0f} KB")
    print(f"  {name:12s} flac {row[0]}   ogg {row[1]}")
