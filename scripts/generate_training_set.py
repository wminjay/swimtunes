#!/usr/bin/env python3
"""Render three distinct original songs for 2-, 4-, and 6-beat kick drills."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from generate_training_demo import (
    SAMPLE_RATE,
    Mix,
    bell,
    cue_tick,
    envelope,
    hat,
    kick,
    midi,
    snare,
    soft_tone,
    transition_riser,
    write_mp3,
)


@dataclass(frozen=True)
class Track:
    slug: str
    title: str
    count: int
    bpm: int
    subdivisions: int
    pattern: tuple[int, ...]
    bars: int
    chords: tuple[tuple[tuple[int, ...], int], ...]
    melody: tuple[int, ...]
    energy: float
    pad_gain: float
    bass_gain: float
    arp_gain: float
    melody_gain: float


TRACKS = (
    Track(
        slug="2-beat-longline",
        title="长线 · 二次腿（原创训练版）",
        count=2,
        bpm=96,
        subdivisions=6,
        pattern=(0, 3),
        bars=40,
        chords=(
            ((52, 59, 64, 67), 40),  # E minor
            ((48, 55, 60, 64), 36),  # C major
            ((50, 55, 59, 62), 43),  # G major
            ((50, 57, 62, 66), 38),  # D major
        ),
        melody=(71, 74, 76, 74, 71, 67, 69, 71, 74, 71, 69, 67),
        energy=0.72,
        pad_gain=0.036,
        bass_gain=0.115,
        arp_gain=0.030,
        melody_gain=0.072,
    ),
    Track(
        slug="4-beat-cruise",
        title="巡航 · 四次腿（原创训练版）",
        count=4,
        bpm=116,
        subdivisions=8,
        pattern=(0, 2, 4, 6),
        bars=34,
        chords=(
            ((45, 52, 57, 60), 45),  # A minor
            ((41, 48, 53, 57), 41),  # F major
            ((48, 55, 60, 64), 48),  # C major
            ((43, 50, 55, 59), 43),  # G major
        ),
        melody=(69, 72, 76, 79, 76, 72, 71, 67, 69, 72, 74, 76),
        energy=0.94,
        pad_gain=0.029,
        bass_gain=0.135,
        arp_gain=0.040,
        melody_gain=0.086,
    ),
    Track(
        slug="6-beat-surge",
        title="浪尖 · 六次腿（原创训练版）",
        count=6,
        bpm=128,
        subdivisions=6,
        pattern=(0, 1, 2, 3, 4, 5),
        bars=48,
        chords=(
            ((50, 57, 62, 65), 38),  # D minor
            ((46, 53, 58, 62), 34),  # B-flat
            ((48, 53, 57, 60), 41),  # F major
            ((48, 55, 60, 64), 36),  # C major
        ),
        melody=(74, 77, 81, 79, 77, 74, 72, 74, 77, 81, 84, 81),
        energy=1.12,
        pad_gain=0.024,
        bass_gain=0.15,
        arp_gain=0.048,
        melody_gain=0.095,
    ),
)


def compose(track: Track) -> np.ndarray:
    subdivision_seconds = 60 / track.bpm / 2
    bar_seconds = subdivision_seconds * track.subdivisions
    intro_bars = 4
    outro_bars = 4
    training_end = track.bars - outro_bars
    duration = track.bars * bar_seconds + 2.0
    mix = Mix(duration)

    for bar in range(track.bars):
        bar_start = bar * bar_seconds
        chord, bass_note = track.chords[bar % len(track.chords)]

        for note_index, note in enumerate(chord):
            pad = soft_tone(
                midi(note),
                bar_seconds * 1.04,
                brightness=0.08 + track.energy * 0.08,
            )
            pad *= envelope(len(pad), 0.2, 0.32)
            mix.add(
                bar_start,
                pad,
                gain=track.pad_gain,
                pan=(note_index - 1.5) * 0.23,
            )

        bass_positions = (0, track.subdivisions // 2)
        if track.count == 4:
            bass_positions = (0, 3, 4, 7)
        elif track.count == 6:
            bass_positions = (0, 2, 3, 5)
        for position_index, subdivision in enumerate(bass_positions):
            bass_note_offset = 12 if track.count == 4 and position_index % 2 else 0
            bass = soft_tone(
                midi(bass_note + bass_note_offset),
                subdivision_seconds * (1.8 if track.count > 2 else 2.7),
                brightness=0.22 + track.energy * 0.1,
            )
            bass *= np.exp(-np.arange(len(bass)) / SAMPLE_RATE * (3.2 + track.energy))
            bass *= envelope(len(bass), 0.006, 0.07)
            mix.add(bar_start + subdivision * subdivision_seconds, bass, gain=track.bass_gain)

        # Each song has its own groove, independent from the training cue layer.
        if track.count == 2:
            mix.add(bar_start, kick(), gain=0.47)
            mix.add(bar_start + 3 * subdivision_seconds, snare(), gain=0.20)
            hat_positions = (0, 2, 3, 5)
        elif track.count == 4:
            mix.add(bar_start, kick(), gain=0.59)
            mix.add(bar_start + 4 * subdivision_seconds, kick(), gain=0.42)
            mix.add(bar_start + 2 * subdivision_seconds, snare(), gain=0.30)
            mix.add(bar_start + 6 * subdivision_seconds, snare(), gain=0.34)
            mix.add(bar_start + 7 * subdivision_seconds, kick(), gain=0.18)
            hat_positions = tuple(range(track.subdivisions))
        else:
            mix.add(bar_start, kick(), gain=0.65)
            mix.add(bar_start + 3 * subdivision_seconds, snare(), gain=0.34)
            mix.add(bar_start + 5 * subdivision_seconds, kick(), gain=0.25)
            hat_positions = tuple(range(track.subdivisions))

        for subdivision in hat_positions:
            mix.add(
                bar_start + subdivision * subdivision_seconds,
                hat(),
                gain=(0.033 + track.energy * 0.032)
                * (1.2 if subdivision in (0, track.subdivisions // 2) else 1.0),
                pan=-0.4 if subdivision % 2 == 0 else 0.4,
            )

        # The relaxed song leaves air between notes; the six-beat song creates
        # a continuous shimmering line; four-beat sits between the two.
        if track.count == 2:
            arp_positions = (0, 2, 4)
        elif track.count == 4:
            arp_positions = (0, 1, 3, 4, 5, 7)
        else:
            arp_positions = tuple(range(track.subdivisions))
        for arp_index, subdivision in enumerate(arp_positions):
            note = chord[(arp_index + bar) % len(chord)] + 12
            mix.add(
                bar_start + subdivision * subdivision_seconds,
                bell(midi(note), 0.3 if track.count > 2 else 0.46),
                gain=track.arp_gain,
                pan=-0.3 + 0.6 * (arp_index / max(1, len(arp_positions) - 1)),
            )

        phrase_every = 4 if track.count == 2 else 2
        if intro_bars <= bar < training_end and bar % phrase_every == 0:
            phrase_offset = (bar * (track.count // 2 + 1)) % len(track.melody)
            melody_positions = (
                (0, track.subdivisions // 2)
                if track.count == 2
                else tuple(range(0, track.subdivisions, 2))
            )
            for note_index, subdivision in enumerate(melody_positions):
                note = track.melody[(phrase_offset + note_index) % len(track.melody)]
                mix.add(
                    bar_start + subdivision * subdivision_seconds,
                    bell(midi(note), 0.62 if track.count == 2 else 0.48),
                    gain=track.melody_gain,
                    pan=-0.22 + note_index * 0.13,
                )

    # One full bar is one complete stroke cycle.  The cue count never changes
    # within a song, so swimmers can lock onto a single motor pattern.
    cue_gain = {2: 0.30, 4: 0.255, 6: 0.215}[track.count]
    for bar in range(intro_bars, training_end):
        bar_start = bar * bar_seconds
        for index, subdivision in enumerate(track.pattern):
            mix.add(
                bar_start + subdivision * subdivision_seconds,
                cue_tick(index),
                gain=cue_gain * (1.18 if index == 0 else 1.0),
                pan=-0.17 if index % 2 == 0 else 0.17,
            )

    # A small pickup teaches the pattern before the continuous drill starts.
    pickup_start = (intro_bars - 1) * bar_seconds + 0.06
    pickup_space = (bar_seconds - 0.25) / track.count
    for index in range(track.count):
        mix.add(pickup_start + index * pickup_space, cue_tick(index), gain=cue_gain * 1.15)

    middle_bar = track.bars // 2
    mix.add(middle_bar * bar_seconds - 0.55, transition_riser(1.2), gain=0.055 * track.energy)
    mastered = np.tanh(mix.audio * (1.2 + track.energy * 0.11))
    peak = np.max(np.abs(mastered))
    if peak:
        mastered *= 0.94 / peak
    fade_samples = round(1.7 * SAMPLE_RATE)
    mastered[-fade_samples:] *= np.linspace(1.0, 0.0, fade_samples)[:, None]
    return mastered


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=Path("samples"))
    parser.add_argument("--track", choices=("all", "2", "4", "6"), default="all")
    args = parser.parse_args()

    selected = TRACKS if args.track == "all" else tuple(t for t in TRACKS if t.count == int(args.track))
    for track in selected:
        audio = compose(track)
        output = args.output_dir / f"swimtunes-original-{track.slug}.mp3"
        write_mp3(audio, output, title=track.title, album="原创游泳分腿频训练")
        print(f"wrote {output} ({len(audio) / SAMPLE_RATE:.1f}s, {track.bpm} BPM)")


if __name__ == "__main__":
    main()
