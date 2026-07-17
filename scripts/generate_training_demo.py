#!/usr/bin/env python3
"""Generate an original 2 -> 4 -> 6 kick-pattern training demo.

The music is synthesized from scratch.  It contains no samples, melodies, or
audio copied from the social-video references used by SwimTunes.
"""

from __future__ import annotations

import argparse
import math
import tempfile
import wave
from pathlib import Path

import av
import numpy as np


SAMPLE_RATE = 44_100
BPM = 112
SUBDIVISION_SECONDS = 60 / BPM / 2  # eighth note in a 6/8 bar
BAR_SECONDS = SUBDIVISION_SECONDS * 6
TOTAL_BARS = 48
TAIL_SECONDS = 2.0
RNG = np.random.default_rng(246246)


def midi(note: int) -> float:
    return 440.0 * 2 ** ((note - 69) / 12)


def envelope(length: int, attack: float, release: float) -> np.ndarray:
    env = np.ones(length, dtype=np.float64)
    attack_samples = min(length, max(1, int(attack * SAMPLE_RATE)))
    release_samples = min(length, max(1, int(release * SAMPLE_RATE)))
    env[:attack_samples] *= np.linspace(0.0, 1.0, attack_samples, endpoint=False)
    env[-release_samples:] *= np.linspace(1.0, 0.0, release_samples)
    return env


class Mix:
    def __init__(self, seconds: float):
        self.audio = np.zeros((math.ceil(seconds * SAMPLE_RATE), 2), dtype=np.float64)

    def add(self, start: float, signal: np.ndarray, gain: float = 1.0, pan: float = 0.0):
        first = max(0, round(start * SAMPLE_RATE))
        last = min(len(self.audio), first + len(signal))
        if last <= first:
            return
        signal = signal[: last - first] * gain
        angle = (max(-1.0, min(1.0, pan)) + 1.0) * math.pi / 4
        self.audio[first:last, 0] += signal * math.cos(angle)
        self.audio[first:last, 1] += signal * math.sin(angle)


def soft_tone(frequency: float, seconds: float, brightness: float = 0.2) -> np.ndarray:
    t = np.arange(round(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    return (
        np.sin(2 * np.pi * frequency * t)
        + brightness * np.sin(2 * np.pi * frequency * 2 * t + 0.4)
        + brightness * 0.35 * np.sin(2 * np.pi * frequency * 3 * t + 1.1)
    ) / (1 + brightness * 1.35)


def kick(seconds: float = 0.28) -> np.ndarray:
    t = np.arange(round(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    frequency = 52 + 105 * np.exp(-t * 22)
    phase = 2 * np.pi * np.cumsum(frequency) / SAMPLE_RATE
    body = np.sin(phase) * np.exp(-t * 14)
    mid = np.sin(2 * np.pi * 185 * t) * np.exp(-t * 32) * 0.18
    click = RNG.standard_normal(len(t)) * np.exp(-t * 90) * 0.06
    return (body + mid + click) * envelope(len(t), 0.002, 0.035)


def snare(seconds: float = 0.19) -> np.ndarray:
    t = np.arange(round(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    noise = RNG.standard_normal(len(t))
    noise = np.concatenate(([0.0], np.diff(noise)))
    noise /= max(1.0, np.max(np.abs(noise)))
    body = np.sin(2 * np.pi * 205 * t) * np.exp(-t * 19)
    return (noise * np.exp(-t * 21) * 0.72 + body * 0.34) * envelope(len(t), 0.001, 0.03)


def hat(seconds: float = 0.055) -> np.ndarray:
    t = np.arange(round(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    noise = RNG.standard_normal(len(t))
    noise = np.concatenate(([0.0], np.diff(noise)))
    noise /= max(1.0, np.max(np.abs(noise)))
    return noise * np.exp(-t * 62) * envelope(len(t), 0.001, 0.012)


def cue_tick(index: int) -> np.ndarray:
    seconds = 0.105
    t = np.arange(round(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    frequency = 720 if index % 2 == 0 else 910
    wooden = (
        np.sin(2 * np.pi * frequency * t)
        + 0.55 * np.sin(2 * np.pi * frequency * 1.47 * t)
        + 0.22 * np.sin(2 * np.pi * frequency * 2.12 * t)
    )
    return wooden * np.exp(-t * 32) * envelope(len(t), 0.001, 0.018) / 1.77


def bell(frequency: float, seconds: float = 0.52) -> np.ndarray:
    t = np.arange(round(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    signal = (
        np.sin(2 * np.pi * frequency * t)
        + 0.34 * np.sin(2 * np.pi * frequency * 2.01 * t + 0.2)
        + 0.15 * np.sin(2 * np.pi * frequency * 3.98 * t + 0.7)
    )
    return signal * np.exp(-t * 5.8) * envelope(len(t), 0.004, 0.08) / 1.49


def transition_riser(seconds: float = 2.6) -> np.ndarray:
    t = np.arange(round(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    frequency = 320 + 820 * (t / seconds) ** 1.8
    phase = 2 * np.pi * np.cumsum(frequency) / SAMPLE_RATE
    noise = RNG.standard_normal(len(t))
    noise = np.convolve(noise, np.ones(32) / 32, mode="same")
    noise /= max(1.0, np.max(np.abs(noise)))
    sweep = np.sin(phase) * 0.42 + noise * 0.28
    return sweep * np.linspace(0.0, 1.0, len(t)) ** 1.7 * envelope(len(t), 0.12, 0.12)


def compose() -> np.ndarray:
    duration = TOTAL_BARS * BAR_SECONDS + TAIL_SECONDS
    mix = Mix(duration)

    chords = (
        ((50, 57, 62, 65), 38),  # D minor
        ((46, 53, 58, 62), 34),  # B-flat
        ((48, 53, 57, 60), 41),  # F major
        ((48, 55, 60, 64), 36),  # C major
    )
    arpeggio_steps = (0, 1, 2, 3, 2, 1)
    melody = (69, 72, 74, 72, 69, 67, 65, 67, 69, 65, 67, 62)

    for bar in range(TOTAL_BARS):
        bar_start = bar * BAR_SECONDS
        chord, bass_note = chords[bar % len(chords)]

        # Warm pad and bass: centered in the frequency range that remains clear
        # on bone-conduction headphones, without relying on deep sub-bass.
        for note_index, note in enumerate(chord):
            pad = soft_tone(midi(note), BAR_SECONDS * 1.05, brightness=0.12)
            pad *= envelope(len(pad), 0.18, 0.3)
            mix.add(bar_start, pad, gain=0.026, pan=(note_index - 1.5) * 0.24)
        for subdivision in (0, 3):
            bass = soft_tone(midi(bass_note), SUBDIVISION_SECONDS * 2.65, brightness=0.32)
            bass *= np.exp(-np.arange(len(bass)) / SAMPLE_RATE * 2.7)
            bass *= envelope(len(bass), 0.007, 0.08)
            mix.add(bar_start + subdivision * SUBDIVISION_SECONDS, bass, gain=0.14)

        # Consistent 6/8 musical pulse beneath the changing training cues.
        mix.add(bar_start, kick(), gain=0.62)
        mix.add(bar_start + 3 * SUBDIVISION_SECONDS, snare(), gain=0.31)
        mix.add(bar_start + 5 * SUBDIVISION_SECONDS, kick(), gain=0.21)
        for subdivision in range(6):
            mix.add(
                bar_start + subdivision * SUBDIVISION_SECONDS,
                hat(),
                gain=0.075 if subdivision in (0, 3) else 0.045,
                pan=-0.38 if subdivision % 2 == 0 else 0.38,
            )
            arp_note = chord[arpeggio_steps[subdivision] % len(chord)] + 12
            mix.add(
                bar_start + subdivision * SUBDIVISION_SECONDS,
                bell(midi(arp_note), 0.28),
                gain=0.037,
                pan=-0.26 + subdivision * 0.1,
            )

        # A sparse original motif marks four-bar phrases.
        if bar >= 4 and bar < 44 and bar % 2 == 0:
            phrase_offset = ((bar - 4) // 2 * 3) % len(melody)
            for note_index, subdivision in enumerate((0, 2, 4)):
                note = melody[(phrase_offset + note_index) % len(melody)]
                mix.add(
                    bar_start + subdivision * SUBDIVISION_SECONDS,
                    bell(midi(note), 0.58),
                    gain=0.085,
                    pan=(-0.22, 0.18, 0.0)[note_index],
                )

    # Training layer: the number of clear wooden ticks per full stroke cycle
    # changes while the underlying song remains steady.
    sections = (
        (4, 16, (0, 3), 0.28),
        (18, 30, (0, 2, 3, 5), 0.25),
        (32, 44, (0, 1, 2, 3, 4, 5), 0.22),
    )
    for first_bar, last_bar, pattern, gain in sections:
        for bar in range(first_bar, last_bar):
            for index, subdivision in enumerate(pattern):
                mix.add(
                    bar * BAR_SECONDS + subdivision * SUBDIVISION_SECONDS,
                    cue_tick(index),
                    gain=gain * (1.18 if subdivision == 0 else 1.0),
                    pan=-0.16 if index % 2 == 0 else 0.16,
                )

    # Transition sweeps and counted pickup hits make mode changes unmistakable.
    for transition_bar, next_count in ((16, 4), (30, 6)):
        mix.add(transition_bar * BAR_SECONDS + 0.25, transition_riser(), gain=0.14)
        pickup_start = (transition_bar + 1) * BAR_SECONDS + 0.12
        spacing = (BAR_SECONDS - 0.3) / next_count
        for index in range(next_count):
            mix.add(pickup_start + index * spacing, cue_tick(index), gain=0.31)

    # Gentle master saturation and peak normalization.
    mastered = np.tanh(mix.audio * 1.28)
    peak = np.max(np.abs(mastered))
    if peak:
        mastered *= 0.94 / peak
    fade_samples = round(1.7 * SAMPLE_RATE)
    mastered[-fade_samples:] *= np.linspace(1.0, 0.0, fade_samples)[:, None]
    return mastered


def write_mp3(
    audio: np.ndarray,
    output: Path,
    *,
    title: str = "流线 2·4·6（原创训练试听）",
    album: str = "原创游泳训练 Demo",
):
    output.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.round(np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")

    with tempfile.TemporaryDirectory(prefix="swimtunes-render-") as directory:
        wav_path = Path(directory) / "render.wav"
        with wave.open(str(wav_path), "wb") as wav_file:
            wav_file.setnchannels(2)
            wav_file.setsampwidth(2)
            wav_file.setframerate(SAMPLE_RATE)
            wav_file.writeframes(pcm.tobytes())

        with av.open(str(wav_path), mode="r") as source, av.open(str(output), mode="w", format="mp3") as target:
            input_stream = next(candidate for candidate in source.streams if candidate.type == "audio")
            output_stream = target.add_stream("libmp3lame", rate=SAMPLE_RATE)
            output_stream.layout = "stereo"
            output_stream.bit_rate = 320_000
            target.metadata.update(
                {
                    "title": title,
                    "artist": "SwimTunes",
                    "album": album,
                    "comment": "Original synthesized demo; no third-party audio samples.",
                }
            )
            for frame in source.decode(input_stream):
                frame.pts = None
                for packet in output_stream.encode(frame):
                    target.mux(packet)
            for packet in output_stream.encode(None):
                target.mux(packet)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("samples/swimtunes-original-2-4-6-demo.mp3"),
    )
    args = parser.parse_args()
    audio = compose()
    write_mp3(audio, args.output)
    print(f"wrote {args.output} ({len(audio) / SAMPLE_RATE:.1f}s, {BPM} BPM)")


if __name__ == "__main__":
    main()
