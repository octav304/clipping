import wave

import numpy as np

from app.services.transcription.providers import load_wav_16k


def write(path, rate=16000, ch=1, width=2, data=None):
    data = np.array([0, 16384, -16384, 32767, -32768], dtype="<i2") if data is None else data
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch); w.setsampwidth(width); w.setframerate(rate); w.writeframes(data.tobytes())


def test_loads_our_wav_as_float_samples(tmp_path):
    f = tmp_path / "a.wav"; write(f)
    x = load_wav_16k(f)
    assert x.dtype == np.float32 and len(x) == 5
    assert np.allclose(x, [0, 0.5, -0.5, 32767 / 32768, -1.0])


def test_other_formats_fall_back_to_the_decoder(tmp_path):
    for kw in ({"rate": 44100}, {"ch": 2, "data": np.zeros(4, dtype="<i2")}):
        f = tmp_path / "b.wav"; write(f, **kw)
        assert load_wav_16k(f) is None
    assert load_wav_16k(tmp_path / "missing.wav") is None
    (tmp_path / "junk.wav").write_bytes(b"not a wav")
    assert load_wav_16k(tmp_path / "junk.wav") is None
