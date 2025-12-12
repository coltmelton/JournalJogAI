from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import BinaryIO

from faster_whisper import WhisperModel
from openai import OpenAI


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
        provider: str = "openai",
        openai_api_key: str | None = None,
        openai_base_url: str = "https://api.openai.com/v1",
        openai_model: str = "whisper-1",
    ) -> None:
        self.provider = (provider or "openai").lower()
        self._openai_client = None
        self._openai_model = openai_model

        if self.provider == "openai":
            self._openai_client = OpenAI(
                api_key=openai_api_key,
                base_url=openai_base_url,
            )
            self.model = None
        else:
            download_root = Path(model_dir or ".models/whisper")
            download_root.mkdir(parents=True, exist_ok=True)

            self.model = WhisperModel(
                model_size,
                device=device,
                compute_type=compute_type,
                download_root=str(download_root),
            )

    def transcribe(self, file_obj: BinaryIO) -> str:
        if self.provider == "openai" and self._openai_client:
            file_obj.seek(0)
            result = self._openai_client.audio.transcriptions.create(
                model=self._openai_model,
                file=file_obj,
                timeout=120,
            )
            transcript = (getattr(result, "text", "") or "").strip()
            return transcript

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
