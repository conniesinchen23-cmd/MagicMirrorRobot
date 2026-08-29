"""Phase 4 speech-to-text interface without a bundled large model."""

from __future__ import annotations

from pathlib import Path


class SpeechToText:
    """Interface placeholder for future speech recognition.

    TODO: Phase 4 will select and integrate a speech-recognition provider.
    """

    def transcribe(self, audio_path: str | Path) -> str:
        """Raise clearly instead of returning fabricated transcription text."""

        del audio_path
        raise NotImplementedError("Speech-to-text will be enabled in Phase 4.")
