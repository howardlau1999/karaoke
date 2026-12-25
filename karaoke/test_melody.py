import json

import numpy as np
import pytest
import soundfile as sf

from karaoke.melody import extract_notes, raised_intervals


def tone(rate, hz, seconds):
    t = np.arange(round(rate*seconds))/rate
    return .2*np.sin(2*np.pi*hz*t)


def test_one_unit_can_have_several_notes(tmp_path):
    lead = tmp_path/'lead.flac'
    rate = 44100
    voice = np.concatenate([tone(rate, 220, .5), tone(rate, 440, .5)])
    sf.write(lead, np.column_stack([voice, .5*voice]), rate, subtype='PCM_24')
    cues = [dict(start=0, end=1, units=[dict(start=.12, end=.92)])]
    notes = extract_notes(lead, cues)
    assert [m for _, _, m in notes] == [57, 69]
    assert .12 <= notes[0][0] < .16
    assert .45 <= notes[0][1] <= notes[1][0] <= .55
    assert .88 < notes[1][1] <= .92
    assert json.loads(json.dumps(notes))[0][2] == 57


def test_overlap_and_display_holds_do_not_extend_notes(tmp_path):
    lead = tmp_path/'lead.wav'
    sf.write(lead, tone(48000, 261.63, 1), 48000, subtype='DOUBLE')
    cues = [dict(start=0, end=.5, units=[dict(start=.1, end=.65)]),
            dict(start=.5, end=1, units=[dict(start=.5, end=1, acoustic_end=.8)])]
    before = json.dumps(cues)
    assert extract_notes(lead, cues) == [(.1, .5, 60), (.5, .8, 60)]
    assert json.dumps(cues) == before
    assert extract_notes(lead, [dict(start=0, end=1)]) == []


def test_rests_and_block_boundary(tmp_path):
    lead = tmp_path/'lead.wav'
    rate = 22050
    audio = np.concatenate([tone(rate, 330, .4), np.zeros(rate*3), tone(rate, 330, 1)])
    sf.write(lead, audio, rate)
    notes = extract_notes(lead, [dict(units=[dict(start=0, end=4.4)])])
    assert [m for _, _, m in notes] == [64, 64]
    assert .35 <= notes[0][1] <= .45
    assert 3.35 <= notes[1][0] <= 3.45
    assert 4.35 <= notes[1][1] <= 4.4


def test_vibrato_keeps_a_single_note(tmp_path):
    lead = tmp_path/'lead.wav'
    rate = 12000
    t = np.arange(rate)/rate
    hz = 220*2**(.6*np.sin(2*np.pi*6*t)/12)
    phase = 2*np.pi*np.cumsum(hz/rate)
    sf.write(lead, .2*np.sin(phase), rate)
    assert extract_notes(lead, [dict(units=[dict(start=0, end=1)])]) == [(0, 1, 57)]


def test_guide_clears_long_lines_and_their_count_in(tmp_path):
    report = tmp_path/'render.json'
    cues = [dict(text='Hi', start=0, end=2),
            dict(text='Open the window and watch the morning sunlight fill the whole room', start=8, end=14),
            dict(text='Hi', start=14, end=16)]
    assert raised_intervals(cues, 'English', report) == [(4, 14)]
    # A missing ruby report must leave enough room even on a playback-only server.
    assert raised_intervals(cues[:1], 'Japanese', report) == [(-4, 2)]


def test_unreliable_audio_is_unlabelled(tmp_path):
    lead = tmp_path/'lead.wav'
    rate = 16000
    noise = np.random.default_rng(1).normal(scale=.1, size=rate)
    audio = np.concatenate([np.zeros(rate), noise, tone(rate, 440, 1)*.0001])
    sf.write(lead, audio, rate, subtype='DOUBLE')
    assert extract_notes(lead, [dict(units=[dict(start=0, end=3)])]) == []
    audio[0] = np.nan
    sf.write(lead, audio, rate, subtype='DOUBLE')
    with pytest.raises(ValueError):
        extract_notes(lead, [dict(units=[dict(start=0, end=3)])])
