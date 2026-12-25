"""Estimate sustained lead notes inside the existing lyric units, in the recorded key."""

import json
from pathlib import Path

import numpy as np
import soundfile as sf

from .subtitles import countdown_events

RATE = 12_000
FPS = 50
HOP = RATE // FPS
WIDTH = 600  # Compare 50 ms of audio with lags up to 200 samples (60 Hz).
WINDOW = WIDTH + 200


def _yin(frames):
    """First reliable minimum of the YIN difference function, as in musicfilm's crosscheck."""
    from scipy.signal import fftconvolve

    x = frames - frames.mean(axis=1, keepdims=True)
    energy = np.pad(np.cumsum(x*x, axis=1), ((0, 0), (1, 0)))
    correlation = fftconvolve(x, x[:, :WIDTH][:, ::-1], mode='valid', axes=1)
    diff = np.maximum(0, energy[:, WIDTH, None] + energy[:, WIDTH:] -
                      energy[:, :WINDOW-WIDTH+1] - 2*correlation)
    cmnd = np.ones_like(diff)
    cmnd[:, 1:] = (diff[:, 1:] * np.arange(1, diff.shape[1]) /
                   (np.cumsum(diff[:, 1:], axis=1) + 1e-12))
    a, b, c = cmnd[:, :-2], cmnd[:, 1:-1], cmnd[:, 2:]
    dips = (b < .2) & (b < a) & (b <= c)
    row = np.arange(len(frames))
    k = np.argmax(dips, axis=1)
    left, centre, right = a[row, k], b[row, k], c[row, k]
    lag = k + 1 + .5*(left-right)/np.maximum(1e-12, left+right-2*centre)
    midi = np.full(len(frames), np.nan)
    voiced = dips.any(axis=1) & (lag >= RATE/1100)
    midi[voiced] = 69 + 12*np.log2(RATE/lag[voiced]/440)
    return midi, np.sqrt(energy[:, -1]/WINDOW)


def _track(lead):
    from scipy.signal import resample_poly

    # Whole-second blocks keep the resampling grid aligned. Carry unfinished
    # windows so a note crossing a block boundary does not acquire a rest.
    pad = (WINDOW-HOP)//2
    tail = np.zeros(pad)
    chunks = []
    with sf.SoundFile(lead) as source:
        for block in source.blocks(4*source.samplerate, dtype='float64', always_2d=True):
            if not np.isfinite(block).all():
                raise ValueError('主唱音轨包含非有限采样')
            mono = resample_poly(block.mean(axis=1), RATE, source.samplerate)
            samples = np.concatenate((tail, mono))
            if source.tell() == source.frames:
                samples = np.pad(samples, (0, pad))
            if len(samples) >= WINDOW:
                frames = np.lib.stride_tricks.sliding_window_view(samples, WINDOW)[::HOP]
                chunks.append(_yin(frames))
                tail = samples[len(frames)*HOP:].copy()
    if not chunks:
        return np.empty(0)
    pitch, rms = (np.concatenate(values) for values in zip(*chunks))
    pitch[rms < max(.0015, .07*np.sqrt(np.mean(rms**2)))] = np.nan
    return pitch


def _sustained(pitch):
    """Keep changes lasting 120 ms, suppress vibrato and leave unvoiced gaps empty."""
    from scipy.ndimage import median_filter

    voiced = np.flatnonzero(np.isfinite(pitch))
    for region in np.split(voiced, np.flatnonzero(np.diff(voiced) > 3) + 1):
        if len(region) < 3:
            continue
        smooth = np.rint(median_filter(pitch[region], size=5, mode='nearest'))
        runs = np.split(region, np.flatnonzero(np.diff(smooth)) + 1)
        sustained = [run for run in runs if len(run) >= 6]
        for run in sustained or [region]:
            first, stop = int(run[0]), int(run[-1])+1
            values = pitch[run]
            note = int(np.rint(np.median(values)))
            if len(values)/(stop-first) >= .45 and np.mean(abs(values-note) <= .65) >= .55:
                yield first, stop, note


def extract_notes(lead: Path, cues: list[dict]) -> list[tuple[float, float, int]]:
    """Return time-ordered (start, end, MIDI) notes, never extending display holds."""
    spans = sorted((unit['start'], min(unit['end'], unit.get('acoustic_end') or unit['end']))
                   for cue in cues for unit in cue.get('units', []))
    if not spans:
        return []
    pitch = _track(lead)
    notes = []
    for i, (start, end) in enumerate(spans):
        if i+1 < len(spans):
            end = min(end, spans[i+1][0])  # Overlapping tails yield to the next onset.
        if not 0 <= start < end < float('inf'):
            continue
        offset = round(start*FPS)
        for first, stop, note in _sustained(pitch[offset:round(end*FPS)]):
            notes.append((max(start, (offset+first)/FPS), min(end, (offset+stop)/FPS), note))
    return notes


def raised_intervals(cues, language, report):
    """Leave an extra row above long captions, including a lifted upper preview."""
    ruby = language in ('Japanese', 'Cantonese')
    readings = {}
    if ruby and report.is_file() and not report.is_symlink():
        try:
            readings = json.loads(report.read_text()).get('furigana', {})
        except (OSError, ValueError, AttributeError):
            pass  # Older publications need not include the layout report.

    def wraps(index, text):
        # The karaoke renderer tries a single line down to its minimum size.
        # Measure only that size, without rasterizing the captions a second time.
        try:
            from PIL import ImageFont

            from .subtitle_style import (
                DEFAULT_STYLE,
                STYLES,
                TOKENS,
                annotated_lines,
                line_width,
                resolve_font,
            )
            style = STYLES[DEFAULT_STYLE]
            width = TOKENS['reference_width'] * (1 - 2*style['safe_x'])
            size = 2*style['single_line_floor']
            path, face, script = resolve_font(text, language=language)
            font = ImageFont.truetype(str(path), size, index=face)
            gap = size*style['latin_tracking_em' if script == 'Latin' else 'tracking_em']
            if not ruby:
                return line_width(text, font, gap) > width*2
            spans = readings[str(index+1)]['spans']
            small = font.font_variant(size=round(size*style['reading_size_em']))
            return len(annotated_lines(text, spans, font, small, gap, width*2, False)) > 1
        except (ImportError, OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
            # A standalone playback server may lack the original font or ruby data.
            return True

    starts = [c['units'][0]['start'] if c.get('units') else c.get('aligned_start', c['start']) for c in cues]
    for event in countdown_events(cues):
        if event['unit'] == 0:
            starts[event['line']] = event['start']
    intervals = []
    for i, cue in enumerate(cues):
        if not wraps(i, cue['text']):
            continue
        end = starts[i+1] if i+1 < len(cues) else cue['end']
        intervals.append((starts[i], end))
    return intervals
