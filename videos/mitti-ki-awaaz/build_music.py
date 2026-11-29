"""Tiny synth instruments used for the background music (no samples, no licences needed)."""
import numpy as np

SR = 44100


def note_freq(n):
    names = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11}
    name, octv = n[:-1], int(n[-1])
    return 440.0 * 2 ** ((names[name] + 12 * (octv + 1) - 69) / 12)


def piano(freq, dur, vel=1.0):
    n = int(SR * dur)
    t = np.arange(n) / SR
    s = np.zeros(n)
    for k in range(1, 8):
        inharm = k * (1 + 0.0004 * k * k)
        s += (1 / k ** 1.6) * np.sin(2 * np.pi * freq * inharm * t) * np.exp(-t * (1.1 + 0.9 * k))
    return s * np.minimum(1, t / 0.006) * vel


def flute(freq, dur, vel=1.0):
    n = int(SR * dur)
    t = np.arange(n) / SR
    vib = 1 + 0.006 * np.sin(2 * np.pi * 5.2 * t) * np.minimum(1, t / 0.4)
    ph = 2 * np.pi * freq * np.cumsum(vib) / SR
    s = np.sin(ph) + 0.25 * np.sin(2 * ph) + 0.08 * np.sin(3 * ph)
    rng = np.random.default_rng(int(freq))
    breath = np.convolve(rng.normal(0, 1, n), np.ones(30) / 30, mode="same") * 0.06
    env = np.minimum(1, t / 0.12) * np.minimum(1, (dur - t) / 0.25).clip(0)
    return (s + breath) * env * vel


def pad(freqs, dur, vel=1.0):
    n = int(SR * dur)
    t = np.arange(n) / SR
    s = np.zeros(n)
    for f in freqs:
        for det in (-0.12, 0.0, 0.12):
            s += np.sin(2 * np.pi * (f + det) * t) + 0.3 * np.sin(4 * np.pi * (f + det) * t)
    env = np.minimum(1, t / 0.6) * np.minimum(1, (dur - t) / 0.8).clip(0)
    return s * env * vel / (len(freqs) * 3)


def reverb(x, secs=2.0, mix=0.3):
    rng = np.random.default_rng(1)
    n = int(SR * secs)
    ir = rng.normal(0, 1, n) * np.exp(-np.arange(n) / SR * 3.2)
    ir[: int(0.02 * SR)] = 0
    ir /= np.sqrt(np.sum(ir ** 2))
    L = len(x) + n
    nfft = 1 << (L - 1).bit_length()
    wet = np.fft.irfft(np.fft.rfft(x, nfft) * np.fft.rfft(ir, nfft), nfft)[: len(x)]
    return x * (1 - mix) + wet * mix * 2.0
