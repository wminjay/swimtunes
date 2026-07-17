#!/usr/bin/env python3
"""Render pop-arranged versions of the three original kick-drill songs."""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from generate_training_demo import (
    SAMPLE_RATE,
    Mix,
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
from generate_training_set import TRACKS, Track


RNG = np.random.default_rng(20260717)


@dataclass(frozen=True)
class Section:
    name: str
    start: int
    bars: int
    energy: float

    @property
    def end(self) -> int:
        return self.start + self.bars


def arrangement() -> tuple[Section, ...]:
    plan = (
        ("intro", 4, 0.30),
        ("verse", 8, 0.58),
        ("pre", 4, 0.76),
        ("chorus", 8, 1.00),
        ("verse2", 8, 0.66),
        ("pre2", 4, 0.82),
        ("chorus2", 8, 1.03),
        ("bridge", 4, 0.50),
        ("final", 8, 1.10),
        ("outro", 4, 0.34),
    )
    sections: list[Section] = []
    start = 0
    for name, bars, energy in plan:
        sections.append(Section(name, start, bars, energy))
        start += bars
    return tuple(sections)


SECTIONS = arrangement()
TOTAL_BARS = SECTIONS[-1].end


def section_for(bar: int) -> Section:
    return next(section for section in SECTIONS if section.start <= bar < section.end)


def smooth_note(frequency: float, seconds: float, brightness: float = 0.5) -> np.ndarray:
    t = np.arange(round(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    phase = 2 * np.pi * frequency * t
    signal = (
        np.sin(phase)
        + brightness * 0.46 * np.sin(phase * 2 + 0.3)
        + brightness * 0.21 * np.sin(phase * 3 + 0.9)
        + brightness * 0.08 * np.sin(phase * 4 + 1.4)
    )
    return signal / (1 + brightness * 0.75)


def electric_piano(frequency: float, seconds: float = 0.8) -> np.ndarray:
    t = np.arange(round(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    phase = 2 * np.pi * frequency * t
    tremolo = 0.91 + 0.09 * np.sin(2 * np.pi * 4.8 * t)
    signal = (
        np.sin(phase)
        + 0.42 * np.sin(phase * 2 + 0.2) * np.exp(-t * 1.5)
        + 0.16 * np.sin(phase * 3.01 + 0.7) * np.exp(-t * 2.8)
    )
    signal *= np.exp(-t * 1.25) * tremolo
    return signal * envelope(len(t), 0.008, 0.12) / 1.48


def pop_pluck(frequency: float, seconds: float = 0.42, softness: float = 0.0) -> np.ndarray:
    t = np.arange(round(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    phase = 2 * np.pi * frequency * t
    signal = (
        np.sin(phase)
        + (0.52 - softness * 0.18) * np.sin(phase * 2 + 0.15)
        + (0.24 - softness * 0.08) * np.sin(phase * 3 + 0.55)
        + 0.09 * np.sin(phase * 5 + 1.1)
    )
    signal *= np.exp(-t * (4.0 - softness * 1.4))
    return signal * envelope(len(t), 0.003, 0.09) / 1.75


def wide_pad(frequency: float, seconds: float) -> np.ndarray:
    t = np.arange(round(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    signal = np.zeros(len(t), dtype=np.float64)
    for cents, phase_offset in ((-8, 0.2), (-3, 1.1), (3, 2.0), (8, 2.8)):
        detuned = frequency * 2 ** (cents / 1200)
        phase = 2 * np.pi * detuned * t + phase_offset
        signal += np.sin(phase) + 0.13 * np.sin(phase * 2 + 0.4)
    signal /= 4.52
    signal *= 0.88 + 0.12 * np.sin(2 * np.pi * 0.33 * t)
    return signal * envelope(len(t), 0.16, 0.36)


def lead_synth(frequency: float, seconds: float = 0.5, bright: float = 0.55) -> np.ndarray:
    t = np.arange(round(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    vibrato = 1 + 0.0027 * np.sin(2 * np.pi * 5.1 * t)
    phase = 2 * np.pi * np.cumsum(frequency * vibrato) / SAMPLE_RATE
    triangle = 2 / np.pi * np.arcsin(np.sin(phase + 0.18))
    signal = 0.68 * np.sin(phase) + bright * 0.38 * triangle
    signal += bright * 0.11 * np.sin(phase * 2 + 0.7)
    return signal * envelope(len(t), 0.018, 0.11) / (1 + bright * 0.3)


def clap(seconds: float = 0.22) -> np.ndarray:
    length = round(seconds * SAMPLE_RATE)
    t = np.arange(length) / SAMPLE_RATE
    signal = np.zeros(length, dtype=np.float64)
    for delay, gain in ((0.0, 1.0), (0.013, 0.72), (0.027, 0.48)):
        first = round(delay * SAMPLE_RATE)
        noise = RNG.standard_normal(length - first)
        noise = np.concatenate(([0.0], np.diff(noise)))
        signal[first:] += noise * gain
    signal /= max(1.0, np.max(np.abs(signal)))
    return signal * np.exp(-t * 18) * envelope(length, 0.001, 0.035)


def crash(seconds: float = 1.65) -> np.ndarray:
    t = np.arange(round(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    noise = RNG.standard_normal(len(t))
    high = np.concatenate(([0.0], np.diff(noise)))
    shimmer = high + 0.35 * np.roll(high, 17) + 0.2 * np.roll(high, 41)
    shimmer /= max(1.0, np.max(np.abs(shimmer)))
    return shimmer * np.exp(-t * 2.45) * envelope(len(t), 0.002, 0.18)


def tom(frequency: float = 145, seconds: float = 0.26) -> np.ndarray:
    t = np.arange(round(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    pitch = frequency + 48 * np.exp(-t * 18)
    phase = 2 * np.pi * np.cumsum(pitch) / SAMPLE_RATE
    signal = np.sin(phase) + 0.19 * np.sin(phase * 2 + 0.4)
    return signal * np.exp(-t * 12) * envelope(len(t), 0.002, 0.045) / 1.19


def chord_order(section_name: str) -> tuple[int, ...]:
    if section_name.startswith("pre"):
        return (1, 3, 0, 3)
    if section_name.startswith("chorus") or section_name == "final":
        return (2, 3, 0, 1)
    if section_name == "bridge":
        return (1, 0, 3, 0)
    return (0, 1, 2, 3)


def add_chord(
    mix: Mix,
    start: float,
    chord: tuple[int, ...],
    seconds: float,
    gain: float,
    instrument,
):
    for index, note in enumerate(chord):
        mix.add(
            start,
            instrument(midi(note), seconds),
            gain=gain,
            pan=(index - 1.5) * 0.21,
        )


def add_drums(
    mix: Mix,
    track: Track,
    section: Section,
    local_bar: int,
    bar_start: float,
    subdivision_seconds: float,
):
    subdivisions = track.subdivisions
    name = section.name
    level = section.energy * track.energy

    if name == "intro":
        if local_bar < 2:
            return
        positions = range(subdivisions) if local_bar == 3 else range(0, subdivisions, 2)
        for subdivision in positions:
            mix.add(
                bar_start + subdivision * subdivision_seconds,
                hat(),
                gain=0.025 + 0.012 * local_bar,
                pan=-0.38 if subdivision % 2 == 0 else 0.38,
            )
        if local_bar == 3:
            mix.add(bar_start, kick(), gain=0.34)
        return

    if name == "bridge" and local_bar < 2:
        # A real breakdown gives the final chorus somewhere to rise from.
        mix.add(bar_start + (subdivisions // 2) * subdivision_seconds, snare(), gain=0.12)
        for subdivision in range(0, subdivisions, 2):
            mix.add(bar_start + subdivision * subdivision_seconds, hat(), gain=0.025)
        return

    if name == "outro":
        mix.add(bar_start, kick(), gain=0.30)
        if local_bar < 2:
            mix.add(
                bar_start + (subdivisions // 2) * subdivision_seconds,
                snare(),
                gain=0.16,
            )
        return

    if track.count == 2:
        kick_positions = (0,) if name.startswith("verse") else (0, 4)
        snare_positions = (3,)
    elif track.count == 4:
        kick_positions = (0, 3, 4, 7) if "chorus" in name or name == "final" else (0, 4, 7)
        snare_positions = (2, 6)
    else:
        kick_positions = (0, 2, 5) if "chorus" in name or name == "final" else (0, 3, 5)
        snare_positions = (3,)

    for subdivision in kick_positions:
        mix.add(bar_start + subdivision * subdivision_seconds, kick(), gain=0.42 + 0.2 * level)
    for subdivision in snare_positions:
        mix.add(bar_start + subdivision * subdivision_seconds, snare(), gain=0.2 + 0.13 * level)
        if "chorus" in name or name == "final":
            mix.add(bar_start + subdivision * subdivision_seconds + 0.009, clap(), gain=0.12 + 0.08 * level)

    hat_step = 2 if name.startswith("verse") and track.count == 2 else 1
    for subdivision in range(0, subdivisions, hat_step):
        accent = 1.25 if subdivision in (0, subdivisions // 2) else 1.0
        mix.add(
            bar_start + subdivision * subdivision_seconds,
            hat(),
            gain=(0.032 + 0.035 * level) * accent,
            pan=-0.4 if subdivision % 2 == 0 else 0.4,
        )

    if name.startswith("pre"):
        # The last bar of each pre-chorus rolls upward into the hook.
        build = (local_bar + 1) / section.bars
        for subdivision in range(subdivisions):
            mix.add(
                bar_start + subdivision * subdivision_seconds,
                snare(),
                gain=0.025 * build * (subdivision + 1),
                pan=-0.18 + 0.36 * subdivision / max(1, subdivisions - 1),
            )

    if ("chorus" in name or name == "final") and local_bar == 0:
        mix.add(bar_start, crash(), gain=0.16 + 0.04 * level, pan=0.12)


def add_bass(
    mix: Mix,
    track: Track,
    section: Section,
    bar_start: float,
    subdivision_seconds: float,
    root: int,
    chord: tuple[int, ...],
):
    if section.name == "intro" and bar_start < 2 * subdivision_seconds * track.subdivisions:
        return
    if section.name == "outro":
        positions = (0,)
    elif track.count == 2:
        positions = (0, 3) if section.energy < 0.9 else (0, 2, 3, 5)
    elif track.count == 4:
        positions = (0, 3, 4, 7)
    else:
        positions = (0, 2, 3, 5)

    for index, subdivision in enumerate(positions):
        note = root
        if index % 3 == 2 and len(chord) > 1:
            note = chord[1] - 12
        seconds = subdivision_seconds * (2.35 if track.count == 2 else 1.65)
        bass = smooth_note(midi(note), seconds, brightness=0.52)
        bass *= np.exp(-np.arange(len(bass)) / SAMPLE_RATE * 3.1)
        bass *= envelope(len(bass), 0.006, 0.075)
        mix.add(
            bar_start + subdivision * subdivision_seconds,
            bass,
            gain=track.bass_gain * (0.68 + section.energy * 0.48),
        )


def add_harmony(
    mix: Mix,
    track: Track,
    section: Section,
    local_bar: int,
    bar_start: float,
    bar_seconds: float,
    subdivision_seconds: float,
    chord: tuple[int, ...],
):
    name = section.name
    # A quiet bed holds the song together while the foreground arrangement
    # changes between verse, chorus, bridge, and outro.
    pad_gain = track.pad_gain * (0.46 + section.energy * 0.54)
    for index, note in enumerate(chord):
        pad = soft_tone(midi(note), bar_seconds * 1.04, brightness=0.12 + track.energy * 0.05)
        pad *= envelope(len(pad), 0.2, 0.34)
        mix.add(bar_start, pad, gain=pad_gain, pan=(index - 1.5) * 0.22)

    if "chorus" in name or name == "final":
        for index, note in enumerate(chord):
            mix.add(
                bar_start,
                wide_pad(midi(note + 12), bar_seconds * 1.03),
                gain=0.019 * section.energy,
                pan=(index - 1.5) * 0.26,
            )
        beat_positions = sorted(
            {round(beat * track.subdivisions / (3 if track.count == 2 else 4)) for beat in range(3 if track.count == 2 else 4)}
        )
        for beat_index, subdivision in enumerate(beat_positions):
            for note_index, note in enumerate(chord):
                mix.add(
                    bar_start + subdivision * subdivision_seconds,
                    pop_pluck(midi(note + 12), 0.35, softness=0.12),
                    gain=0.021 + 0.004 * section.energy,
                    pan=(note_index - 1.5) * 0.2 + (0.05 if beat_index % 2 else -0.05),
                )
    elif name.startswith("pre"):
        positions = range(0, track.subdivisions, 2)
        for subdivision in positions:
            for note_index, note in enumerate(chord):
                mix.add(
                    bar_start + subdivision * subdivision_seconds,
                    pop_pluck(midi(note + 12), 0.34, softness=0.25),
                    gain=0.018 + local_bar * 0.0025,
                    pan=(note_index - 1.5) * 0.18,
                )
    elif name == "bridge":
        if local_bar % 2 == 0:
            add_chord(mix, bar_start, chord, bar_seconds * 0.78, 0.045, electric_piano)
    elif name != "outro":
        positions = (0, track.subdivisions // 2)
        for position in positions:
            add_chord(
                mix,
                bar_start + position * subdivision_seconds,
                chord,
                subdivision_seconds * 2.3,
                0.026 + section.energy * 0.012,
                electric_piano,
            )


def add_melody(
    mix: Mix,
    track: Track,
    section: Section,
    local_bar: int,
    bar_start: float,
    subdivision_seconds: float,
):
    name = section.name
    if name in {"intro", "outro"}:
        if local_bar not in (2, 3):
            return
        positions = (0, track.subdivisions // 2)
        gain = track.melody_gain * 0.48
    elif name.startswith("verse"):
        if local_bar % 2:
            return
        positions = (0, track.subdivisions // 2)
        gain = track.melody_gain * 0.62
    elif name.startswith("pre"):
        positions = tuple(range(0, track.subdivisions, 2))
        gain = track.melody_gain * (0.64 + local_bar * 0.08)
    elif name == "bridge":
        if local_bar < 2:
            positions = (0,)
        else:
            positions = tuple(range(0, track.subdivisions, 2))
        gain = track.melody_gain * 0.58
    else:
        # The repeated two-bar hook is what makes these feel like songs rather
        # than metronomes.  The final chorus adds an octave answer.
        if track.count == 2:
            positions = (0, 2, 3, 5)
        elif track.count == 4:
            positions = (0, 2, 3, 5, 6)
        else:
            positions = (0, 1, 2, 4, 5)
        gain = track.melody_gain * (1.02 if name == "final" else 0.88)

    phrase_group = 2 if name.startswith("chorus") or name == "final" else 4
    phrase_offset = ((local_bar % phrase_group) * len(positions) + section.start) % len(track.melody)
    for index, subdivision in enumerate(positions):
        note = track.melody[(phrase_offset + index) % len(track.melody)]
        duration = subdivision_seconds * (1.75 if track.count == 2 else 1.45)
        mix.add(
            bar_start + subdivision * subdivision_seconds,
            lead_synth(midi(note), duration, bright=0.36 + track.energy * 0.2),
            gain=gain,
            pan=-0.17 + 0.34 * (index / max(1, len(positions) - 1)),
        )
        if name == "final" and index % 2 == 0:
            mix.add(
                bar_start + subdivision * subdivision_seconds + 0.018,
                lead_synth(midi(note + 12), duration * 0.78, bright=0.3),
                gain=gain * 0.24,
                pan=0.22,
            )


def compose(track: Track) -> np.ndarray:
    beats_per_bar = 3 if track.count == 2 else 4
    bar_seconds = 60 / track.bpm * beats_per_bar
    subdivision_seconds = bar_seconds / track.subdivisions
    duration = TOTAL_BARS * bar_seconds + 2.2
    mix = Mix(duration)

    for bar in range(TOTAL_BARS):
        section = section_for(bar)
        local_bar = bar - section.start
        order = chord_order(section.name)
        chord, root = track.chords[order[local_bar % len(order)]]
        bar_start = bar * bar_seconds

        add_harmony(
            mix,
            track,
            section,
            local_bar,
            bar_start,
            bar_seconds,
            subdivision_seconds,
            chord,
        )
        add_bass(mix, track, section, bar_start, subdivision_seconds, root, chord)
        add_drums(mix, track, section, local_bar, bar_start, subdivision_seconds)
        add_melody(mix, track, section, local_bar, bar_start, subdivision_seconds)

        # Tom fills and risers announce large song-form changes.
        if local_bar == section.bars - 1 and section.name not in {"outro", "intro"}:
            for index, subdivision in enumerate(range(max(0, track.subdivisions - 3), track.subdivisions)):
                mix.add(
                    bar_start + subdivision * subdivision_seconds,
                    tom(170 - index * 28),
                    gain=0.13 + 0.025 * index,
                    pan=-0.22 + index * 0.22,
                )
        if section.name.startswith("pre") and local_bar == section.bars - 1:
            riser_seconds = min(2.2, bar_seconds * 0.95)
            mix.add(
                bar_start + bar_seconds - riser_seconds,
                transition_riser(riser_seconds),
                gain=0.11,
                pan=0.08,
            )

    # The functional layer stays constant inside each song, but sits like a
    # signature percussion instrument instead of dominating the arrangement.
    cue_gain = {2: 0.23, 4: 0.19, 6: 0.16}[track.count]
    for bar in range(SECTIONS[1].start, SECTIONS[-1].start):
        section = section_for(bar)
        section_gain = 0.88 if section.name == "bridge" else 1.0
        for index, subdivision in enumerate(track.pattern):
            mix.add(
                bar * bar_seconds + subdivision * subdivision_seconds,
                cue_tick(index),
                gain=cue_gain * section_gain * (1.17 if index == 0 else 1.0),
                pan=-0.15 if index % 2 == 0 else 0.15,
            )

    # Teach the pattern once, then let the track behave like music.
    pickup_start = (SECTIONS[0].end - 1) * bar_seconds + 0.08
    pickup_spacing = (bar_seconds - 0.28) / track.count
    for index in range(track.count):
        mix.add(pickup_start + index * pickup_spacing, cue_tick(index), gain=cue_gain * 1.22)

    mastered = np.tanh(mix.audio * (1.23 + track.energy * 0.12))
    peak = np.max(np.abs(mastered))
    if peak:
        mastered *= 0.94 / peak
    fade_samples = round(2.0 * SAMPLE_RATE)
    mastered[-fade_samples:] *= np.linspace(1.0, 0.0, fade_samples)[:, None]
    return mastered


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=Path("assets/training"))
    parser.add_argument("--track", choices=("all", "2", "4", "6"), default="all")
    args = parser.parse_args()

    selected = TRACKS if args.track == "all" else tuple(track for track in TRACKS if track.count == int(args.track))
    for track in selected:
        audio = compose(track)
        output = args.output_dir / f"swimtunes-{track.slug}.mp3"
        title = track.title.replace("原创训练版", "原创流行编曲版")
        write_mp3(audio, output, title=title, album="SwimTunes 原创游泳训练")
        print(f"wrote {output} ({len(audio) / SAMPLE_RATE:.1f}s, {track.bpm} BPM)")


if __name__ == "__main__":
    main()
