"""Where every word of a piece begins: what the speech model says, put right with the sound. The voice is made up here."""

import math
import random
from array import array

import pytest

from converter.audio import speech, word_times
from converter.audio.pauses import Pause
from converter.audio.transcript import SHORT, fitted
from test_listening import told

WHISPER = sorted(set(speech._TIMED.values()))
# The made-up voice says four words, with a pause after the second: when each begins and ends.
SPOKEN = (0.30, 0.62), (0.70, 1.00), (1.40, 1.75), (1.80, 1.95)
BEGINS = [start for start, _ in SPOKEN]


def voice(hiss=0, music=0, spoken=SPOKEN, seconds=2):
    """Two seconds: a hum with overtones for every word, that swells in 20 ms, and silence, a hiss or music around it.
    The music is two tones that beat, as loud as music under them."""
    chance, found = random.Random(1), array("h")
    for n in range(seconds * word_times.RATE):
        at = n / word_times.RATE
        loud = max((min(1, (at - start) / 0.02, (end - at) / 0.03) for start, end in spoken if start <= at < end), default=0)
        hum = math.sin(n / 9) + 0.5 * math.sin(n / 4.5) + 0.3 * math.sin(n / 2.1)
        tune = (math.sin(n / 23) + 0.6 * math.sin(n / 13.7)) * (0.75 + 0.25 * math.sin(at * 31))
        found.append(round(6000 * loud * hum + hiss * chance.uniform(-1, 1) + music * tune))
    return found


VOICE = voice()


def told_by_parakeet(*parts):
    """What parakeet-cli writes with -ps, for (part, step at which it begins, steps that it takes). A step is 0.08 s."""
    lines, before = ["Processing file: 0.wav"], 0
    for number, (text, step, steps) in enumerate(parts):
        # A mark gets the moment at which the part before it ends.
        start, end = (step * 8, (step + steps) * 8) if any(map(str.isalnum, text)) else (before, before)
        lines.append(f'  [{number:2}] id= 1 frame={step:3} dur_idx= {steps} dur_val= {steps} p=0.99 plog=-0.01 t0={start:4} '
                     f't1={end:4} word_start={"true" if text.startswith(speech._BEGINS) else "false"} "{text}"')
        before = end
    return "\n".join(lines).encode()


def starts(found):
    return [start for start, *_ in found]


def test_every_model_has_weights():
    """Also the ones that nobody measured: they take those of the model that is most like them."""
    assert all(len(word_times._weights(name)[0]) == 3 for name in WHISPER) and len(WHISPER) == 12
    assert len(word_times._weights(word_times.PARAKEET)[0]) == 12
    assert all(len(word_times._weights(name)[1]) == 4 for name in [*WHISPER, word_times.PARAKEET])


def test_what_is_known_of_the_part_before_a_word():
    """When that began and ended and what it was, and the first part of the word itself."""
    content = told((" The", 640), (" Wolf", 674), (" Prom", 710), ("ise", 740), (".", 742), (" Plop", 980))
    assert speech._timed_words(content)[1] == [
        (0, 0, "", " The"), (0, 6.4, " The", " Wolf"), (6.4, 6.74, " Wolf", " Prom"), (7.4, 7.42, ".", " Plop")]
    # A word takes its time from the part after its quotation mark, and so what is known of it too.
    quoted = told((" Tears", 640), (' "', 650), ("'", 655), ("Cur", 900), ("ious", 930), ('"', 935))
    assert speech._timed_words(quoted)[1] == [(0, 0, "", " Tears"), (6.5, 6.55, "'", "Cur")]
    # Parakeet: a mark is where its steps say, not where its time says.
    said = told_by_parakeet(("▁O", 4, 1), ("ne", 5, 2), (".", 8, 4), ("▁two", 18, 3))
    (words, about), = speech._timed_tokens(said)
    assert words == [(0.32, 0.4, "One."), (1.44, 1.68, "two")]
    assert about == [(0.32, 0.32, "", "O"), (pytest.approx(0.64), pytest.approx(0.96), ".", "two")]


@pytest.mark.parametrize("model", WHISPER)
def test_the_line_between_two_words(model):
    """Whisper puts it too early after a long word and too late after a short one."""
    words = [(0, 0.3, "so"), (0.3, 0.7, "it"), (0.7, 1, "was")]

    def expected(before, first):
        return word_times.expected(words, [(0, 0, "", "so"), (0, 0.3, before, first), (0.3, 0.7, first, "was")], model)[1][0]
    assert expected("extraordinary", "a") > expected("so", "it") > expected("a", "extraordinary")


@pytest.mark.parametrize("parts", [
    ((" One", 64), (" two", 100), (".", 138), (" Three", 176), (" four", 196)),     # the full stop takes the pause
    ((" One", 64), (" two", 100), (".", 102), (" Three", 176), (" four", 196)),     # the pause is in the word after it
    ((" One", 64), (" two", 100), (".", 176), (" Three", 176), (" four", 196)),     # that word got no time of its own
    ((" One", 64), (" two", 100), (" three", 176), (" four", 196))])                # Whisper noticed no pause
@pytest.mark.parametrize("model", WHISPER)
def test_where_the_words_begin(parts, model):
    """Whatever Whisper makes of the pause: the word after it begins where the pause ends, and the others where the voice
    swells. These times are the same for every model, and a model that draws its lines late, such as Tiny, then looks for
    the word before the pause a little early."""
    words, about = speech._timed_words(told(*parts))
    found = word_times.begun(words, about, VOICE, model)
    assert starts(found) == pytest.approx(BEGINS, abs=0.08) and found[2][0] == pytest.approx(1.4, abs=0.02)
    assert [(end, word) for _, end, word in found] == [(end, word) for _, end, word in words]


@pytest.mark.parametrize("model", WHISPER)
def test_the_last_word_of_a_sentence_stays_before_the_pause(model):
    """Whisper can end the first part of that word after the pause, most of all the small models. It was said before."""
    words, about = speech._timed_words(told((" One", 64), (" two", 176), (".", 178), (" Three", 196), (" four", 216)))
    found = word_times.begun(words, about, VOICE, model)
    assert 0.6 <= found[1][0] < 1 and starts(found) == sorted(starts(found))
    # Its first part ends before the pause too, so that the transcript does not put the word after the pause.
    assert found[1][1] == pytest.approx(1, abs=0.05)
    assert fitted(found, 0, [Pause(1, 1.4)])[1] == (pytest.approx(found[1][0], abs=0.006), "two.")


def test_a_word_that_the_model_left_in_a_long_silence():
    """Around a heading, Whisper can end the first part of a word deep in the silence, where no word begins. The first
    word after the silence is then where the silence ends, and the last word of the heading where it was said."""
    # Two words, a silence of a second and a half, and three words.
    spoken = (0.30, 0.62), (0.70, 1.00), (2.60, 2.95), (3.00, 3.15), (3.25, 3.55)
    opening = voice(spoken=((0.93, 1.25), (1.33, 1.63), (1.70, 1.95), (2.05, 2.35), (2.45, 2.75)), seconds=3)
    heading, ending = voice(spoken=spoken, seconds=4), voice(spoken=spoken[:2], seconds=3)
    # What the speech finder hears in them. It only counts if it hears most of the words.
    heard, heard_first = [(0.28, 1.08), (2.58, 3.58)], [(0.9, 2.78)]
    for model in WHISPER:
        # A piece that begins in the silence after a heading. Its first word would be marked a second early.
        first = (" One", 16), (" two", 163), (" three", 196), (" four", 235), (" five", 275)
        found = word_times.begun(*speech._timed_words(told(*first)), opening, model, heard_first)
        assert starts(found)[:2] == pytest.approx([0.93, 1.33], abs=0.08), model
        # The model ended the second word where it ends, and left the third in the silence.
        after = speech._timed_words(told((" One", 64), (" two", 100), (".", 102), (" Three", 230), (" four", 316),
                                         (" five", 355)))
        found = word_times.begun(*after, heading, model, heard)
        assert found[2][0] == pytest.approx(2.6, abs=0.08) and starts(found) == sorted(starts(found)), model
        # It ended the second word in the silence. There is sound for that word before the silence, so it was said there.
        late = (" One", 60), (" two", 190), (" Three", 296), (" four", 316), (" five", 355)
        found = word_times.begun(*speech._timed_words(told(*late)), heading, model, heard)
        assert starts(found)[1:3] == pytest.approx([0.7, 2.6], abs=0.08), model
        # A piece that ends in the silence does not tell where the silence ends, so such a word stays where the model
        # has it.
        words, about = speech._timed_words(told((" One", 64), (" two", 100), (".", 102), (" Three", 230)))
        assert word_times.begun(words, about, ending, model, heard[:1])[2][0] == pytest.approx(2.1, abs=0.01), model
        # So it does if the speech finder hears somebody in the silence: a word that is said softly is quiet too.
        soft = [heard[0], (1.6, 1.9), heard[1]]
        assert word_times.begun(*after, heading, model, soft)[2][0] == pytest.approx(2.1, abs=0.01), model
        # And without a speech finder, and where the loudness shows no silence because music plays.
        assert word_times.begun(*after, heading, model)[2][0] == pytest.approx(2.1, abs=0.01), model
        music = voice(music=2500, spoken=spoken, seconds=4)
        assert word_times.begun(*after, music, model, heard)[2][0] == pytest.approx(2.1, abs=0.01), model
        # A note of the model has no sound to look for. It stays where it is, and the word after it is the first one.
        found = word_times.begun(*speech._timed_words(told((" (", 4), ("music", 12), (")", 16), (" One", 120), *first[1:])),
                                 opening, model, heard_first)
        assert found[0][0] == 0 and starts(found)[1:3] == pytest.approx([0.93, 1.33], abs=0.08), model


@pytest.mark.parametrize("parts", [
    (("▁One", 4, 2), ("▁two", 9, 3), (".", 12, 4), ("▁Three", 18, 3), ("▁four", 23, 2)),
    (("▁O", 4, 1), ("ne", 5, 2), ("▁two", 9, 3), (".", 12, 1), ("▁Th", 18, 1), ("ree", 19, 3), ("▁four", 23, 2)),
    (("▁One", 5, 2), ("▁two", 10, 3), ("▁three", 19, 3), ("▁four", 24, 1))])         # a step late, and no full stop
def test_where_the_words_of_parakeet_begin(parts):
    (words, about), = speech._timed_tokens(told_by_parakeet(*parts))
    found = word_times.begun(words, about, VOICE, word_times.PARAKEET)
    assert starts(found) == pytest.approx(BEGINS, abs=0.05) and found[2][0] == pytest.approx(1.4, abs=0.02)


def test_a_recording_that_hisses():
    """Its pauses are not silent, and they are pauses all the same."""
    hissing = voice(hiss=150)
    assert [after / 200 for _, after in word_times.Sound(hissing).stretches] == pytest.approx([0.3, 1.4], abs=0.03)
    words, about = speech._timed_words(told((" One", 64), (" two", 100), (".", 176), (" Three", 176), (" four", 196)))
    assert starts(word_times.begun(words, about, hissing, "small")) == pytest.approx(BEGINS, abs=0.05)


def test_music_under_the_voice():
    """No moment of it is quiet, so only the speech finder knows where the pause is. Without it, the word after the pause
    is put where the word before it ends."""
    music = voice(music=2500)
    assert not word_times.Sound(music).stretches
    heard = [(0.28, 1.02), (1.38, 1.97)]
    assert [after / 200 for _, after in word_times.Sound(music, heard).stretches] == pytest.approx([0.28, 1.38], abs=0.006)
    pause_in_the_word, no_pause = told((" One", 64), (" two", 100), (".", 102), (" Three", 176), (" four", 196)), told(
        (" One", 64), (" two", 100), (" three", 176), (" four", 196))
    for model in WHISPER:
        words, about = speech._timed_words(pause_in_the_word)
        assert word_times.begun(words, about, music, model)[2][0] < 1.2
        for said in pause_in_the_word, no_pause:
            words, about = speech._timed_words(said)
            found = word_times.begun(words, about, music, model, heard)
            assert found[2][0] == pytest.approx(1.4, abs=0.08) and starts(found) == sorted(starts(found)), model
    (words, about), = speech._timed_tokens(told_by_parakeet(("▁One", 4, 2), ("▁two", 9, 3), (".", 12, 4), ("▁Three", 18, 3),
                                                            ("▁four", 23, 2)))
    assert word_times.begun(words, about, music, word_times.PARAKEET, heard)[2][0] == pytest.approx(1.4, abs=0.08)


def test_a_speech_finder_that_does_not_hear_this_voice():
    """Where it hears nobody is no pause then: the words would all be put at the few moments that it did hear."""
    words, about = speech._timed_words(told((" One", 64), (" two", 100), (".", 138), (" Three", 176), (" four", 196)))
    usual = word_times.begun(words, about, VOICE, "small")
    assert word_times.begun(words, about, VOICE, "small", [(0.0, 0.2)]) == usual
    assert word_times.begun(words, about, VOICE, "small", []) == usual
    # In a recording without music it hears the same pauses as the loudness shows.
    assert word_times.begun(words, about, VOICE, "small", [(0.28, 1.02), (1.38, 1.97)]) == usual


def test_the_speech_finder_is_left_out_without_music():
    """It hears a word that begins softly late. Where the loudness shows the pauses anyway, that would only put the word
    after such a pause too late."""
    several = VOICE * 5
    heard = [(start + 2 * n, end + 2 * n) for n in range(5) for start, end in ((0.28, 1.02), (1.38, 1.97))]
    heard[3] = heard[3][0] + 0.06, heard[3][1]
    assert word_times.Sound(several, heard).stretches == word_times.Sound(several).stretches
    # The first word of a piece is the one that it hears late most often.
    late = [(heard[0][0] + 0.2, heard[0][1]), *heard[1:]]
    assert word_times.Sound(several, late).stretches == word_times.Sound(several).stretches
    # Under music it is all there is, late or not.
    ends = [after / 200 for _, after in word_times.Sound(voice(music=2500) * 5, heard).stretches]
    assert ends[:4] == pytest.approx([0.28, 1.38, 2.28, 3.44], abs=0.006)


def test_the_words_stay_in_order():
    """Two words at one moment, as in 'by Terry', and words past the end of the sound."""
    parts = (" One", 64), (" two", 100), (" by", 176), (" Terry", 176), (" and", 230), (" more", 300)
    words, about = speech._timed_words(told(*parts))
    found = word_times.begun(words, about, VOICE, "small")
    times = starts(found)
    assert times == sorted(times) and times[-1] < 2 and [word for *_, word in found] == [word for *_, word in words]
    # Within the sound, every word gets the time that the transcript needs to show it.
    assert all(after - before >= SHORT - 0.001 for before, after in zip(times[:4], times[1:5]))
    assert all(end >= start for start, end, _ in found)


def test_no_sound_and_no_words():
    words, about = speech._timed_words(told((" One", 64), (" two", 100), (".", 138), (" Three", 176), (" four", 196)))
    assert word_times.begun([], [], VOICE, "small") == []
    assert word_times.begun(words, about, array("h", [5] * 50), "small") == words       # less than a frame of sound
    silent = starts(word_times.begun(words, about, array("h", [0] * 32000), "small"))
    assert silent == sorted(silent) and silent == pytest.approx(starts(words), abs=0.3)


def test_words_without_spaces_get_a_place():
    words, about = speech._timed_words(told(("狼", 50), ("と", 80), ("香辛料", 150), ("。", 160)))
    found = word_times.begun(words, about, VOICE, "small")
    assert [word for *_, word in found] == ["狼", "と", "香辛料。"] and starts(found) == sorted(starts(found))
