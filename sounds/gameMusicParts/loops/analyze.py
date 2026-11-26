#!/usr/bin/env python3
"""Pure-stdlib analysis of the loop sources: where the musical content ends,
how long the tail is, and the shared musical period (via onset autocorrelation).
"""
import array, subprocess, sys, math

SR = 44100
ROOT = "../"
FILES = [ROOT + f for f in
         ["daHornet_2.wav", "GMS_2.wav", "PoiZone_2.wav", "Whistle_2.wav", "untitleeed.mp3"]]
HOP = 441  # 10 ms


def load(path):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-f", "s16le", "-ac", "1", "-ar", str(SR), "-"],
        capture_output=True, check=True).stdout
    a = array.array("h")
    a.frombytes(raw)
    return a


def envelope(a):
    """RMS per 10 ms hop, in dBFS."""
    out = []
    for i in range(0, len(a) - HOP, HOP):
        s = 0
        for v in a[i:i + HOP]:
            s += v * v
        rms = math.sqrt(s / HOP) / 32768.0
        out.append(20 * math.log10(rms) if rms > 0 else -120.0)
    return out


def last_above(env, thresh):
    for i in range(len(env) - 1, -1, -1):
        if env[i] > thresh:
            return i * HOP / SR
    return 0.0


def period(env):
    """Beat period from autocorrelation of the onset envelope."""
    flux = [0.0]
    for i in range(1, len(env)):
        flux.append(max(0.0, env[i] - env[i - 1]))
    m = sum(flux) / len(flux)
    f = [max(0.0, v - m) for v in flux]
    best, best_lag = -1e18, None
    lo, hi = int(0.25 * 100), int(2.5 * 100)  # 0.25 s .. 2.5 s
    for lag in range(lo, hi):
        s = 0.0
        for i in range(len(f) - lag):
            s += f[i] * f[i + lag]
        s /= (len(f) - lag)
        if s > best:
            best, best_lag = s, lag
    return best_lag / 100.0 if best_lag else None


data = {}
for name in FILES:
    a = load(name)
    env = envelope(a)
    dur = len(a) / SR
    kinds = {
        "end_-60dB": last_above(env, -60),
        "end_-50dB": last_above(env, -50),
        "end_-40dB": last_above(env, -40),
        "end_-30dB": last_above(env, -30),
    }
    beat = period(env)
    data[name] = (dur, kinds, beat, env)
    print(f"{name}")
    print(f"  duration      : {dur:.4f}s")
    print(f"  content ends  : -30dB {kinds['end_-30dB']:.3f}s  -40dB {kinds['end_-40dB']:.3f}s "
          f" -50dB {kinds['end_-50dB']:.3f}s  -60dB {kinds['end_-60dB']:.3f}s")
    print(f"  beat period   : {beat:.4f}s  (=> {60/beat:.2f} BPM)" if beat else "  beat period   : ?")
    if beat:
        print(f"  bars (4 beats): {dur / (4*beat):.3f}   beats: {dur/beat:.3f}")
    print(f"  head level    : {max(env[:20]):.1f} dBFS   tail level: {env[-20] if env else 0:.1f} dBFS")
    print()

print("=== cross-file beat period agreement ===")
for n, (d, k, b, e) in data.items():
    if b:
        print(f"  {n:18s} beat {b:.4f}s  bar {4*b:.4f}s  dur/bar {d/(4*b):.3f}")
