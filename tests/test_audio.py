from array import array

import numpy

from quack_audio import Microphone


def test_level_is_the_loudest_sample():
    microphone = Microphone()
    microphone.numpy = numpy
    microphone._capture(array("h", [3, -32768, 100]).tobytes(), 3, None, None)
    assert (microphone.level, microphone.peak) == (32768, 32768)
    microphone._capture(array("h", [-5, 2]).tobytes(), 2, None, None)
    assert (microphone.level, microphone.peak) == (5, 32768)
    assert len(microphone.frames) == 2
