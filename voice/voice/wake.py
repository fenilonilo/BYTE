"""openWakeWord behind the Detector protocol. Model wrapper, verified by hand."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import numpy as np
from openwakeword.model import Model

if TYPE_CHECKING:
    from numpy.typing import NDArray


class WakeWord:
    def __init__(self, model: str, vad_threshold: float = 0.0) -> None:
        # vad_threshold > 0 runs openWakeWord's bundled Silero VAD: no voice, score 0
        self._model = Model(
            wakeword_models=[model], inference_framework="onnx", vad_threshold=vad_threshold
        )

    def __call__(self, frame: bytes) -> float:
        scores = cast("dict[str, float]", self._model.predict(np.frombuffer(frame, dtype=np.int16)))
        return float(max(scores.values(), default=0.0))  # np.float32 would print as a repr

    def features(self) -> NDArray[np.float32]:
        """The wake model's current input window, flattened."""
        name = next(iter(self._model.models))
        window = self._model.preprocessor.get_features(self._model.model_inputs[name])
        return np.asarray(window, dtype=np.float32).flatten()

    def reset(self) -> None:
        self._model.reset()
