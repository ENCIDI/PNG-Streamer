"""What every speech engine is: it turns text into mono float32 samples and their rate."""
import io
import wave
from typing import Dict, List, Tuple

import numpy

Audio = Tuple[numpy.ndarray, int]


def from_wav(data: bytes) -> Audio:
    with wave.open(io.BytesIO(data)) as w:
        rate, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width == 2:
        samples = numpy.frombuffer(raw, dtype="<i2").astype(numpy.float32) / 32768.0
    elif width == 1:
        samples = (numpy.frombuffer(raw, dtype=numpy.uint8).astype(numpy.float32) - 128.0) / 128.0
    else:
        samples = numpy.frombuffer(raw, dtype="<i4").astype(numpy.float32) / 2147483648.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return samples.astype(numpy.float32), rate


class Engine:
    id = ""
    name = ""

    def available(self) -> bool:
        return False

    def voices(self) -> List[Dict[str, str]]:
        return []

    def synthesize(self, text: str, voice: str, rate: float, pitch: float) -> Audio:
        raise NotImplementedError
