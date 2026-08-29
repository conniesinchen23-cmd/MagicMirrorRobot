"""Phase 6 text-to-speech interface without extra runtime dependencies."""


class TextToSpeech:
    """Interface placeholder for future speech synthesis.

    TODO: Phase 6 will select and integrate a text-to-speech provider.
    """

    def speak(self, text: str) -> None:
        """Raise clearly instead of silently claiming audio was produced."""

        del text
        raise NotImplementedError("Text-to-speech will be enabled in Phase 6.")
