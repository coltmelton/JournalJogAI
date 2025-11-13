from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import BinaryIO

from faster_whisper import WhisperModel


class SpeechClient:
    """
    Thin wrapper around faster-whisper so we can reuse the same STT model
    for every transcription request without repeatedly loading it.
    """

    def __init__(
        self,
        model_size: str = "small",
        model_dir: str | None = None,
        device: str = "cpu",
        compute_type: str = "int8",
    ) -> None:
        download_root = Path(model_dir or ".models/whisper")
        download_root.mkdir(parents=True, exist_ok=True)

        self.model = WhisperModel(
            model_size,
            device=device,
            compute_type=compute_type,
            download_root=str(download_root),
        )

    def transcribe(self, file_obj: BinaryIO) -> str:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".webm") as tmp:
            file_obj.seek(0)
            tmp.write(file_obj.read())
            tmp_path = tmp.name

        try:
            segments, _ = self.model.transcribe(tmp_path, beam_size=1)
            transcript = " ".join(segment.text.strip() for segment in segments).strip()
            return transcript
        finally:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
