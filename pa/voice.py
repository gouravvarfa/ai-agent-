"""Voice through Sarvam AI: speech-to-text and text-to-speech."""
from __future__ import annotations

import base64

import httpx

from .net import tls

STT_URL = "https://api.sarvam.ai/speech-to-text"
TTS_URL = "https://api.sarvam.ai/text-to-speech"
STT_MAX_SECONDS = 30   # Sarvam's REST limit; longer audio needs the batch API
TTS_MAX_CHARS = 2500


class VoiceError(RuntimeError):
    pass


class SarvamVoice:
    def __init__(
        self,
        api_key: str,
        stt_model: str = "saaras:v4",
        stt_mode: str = "translit",
        tts_model: str = "bulbul:v4-flash",
        tts_speaker: str = "ishita_enhi_customer",
        tts_language: str = "en-IN",   # the PA speaks English; the CEO may still speak Hindi or Hinglish
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ):
        self.stt_model, self.stt_mode = stt_model, stt_mode
        self.tts_model, self.tts_speaker, self.tts_language = tts_model, tts_speaker, tts_language
        self._http = httpx.Client(
            timeout=timeout, transport=transport, headers={"api-subscription-key": api_key}, verify=tls()
        )

    def transcribe(self, audio: bytes, filename: str = "voice.wav", content_type: str = "audio/wav") -> str:
        resp = self._http.post(
            STT_URL,
            files={"file": (filename, audio, content_type)},
            data={"model": self.stt_model, "mode": self.stt_mode, "language_code": "hi-IN"},
        )
        if resp.status_code != 200:
            raise VoiceError(f"Sarvam STT HTTP {resp.status_code}")
        return str(resp.json().get("transcript") or "").strip()

    def speak(self, text: str) -> bytes:
        """MP3 bytes, played by the browser in the meeting room."""
        audio = b""
        for chunk in split_text(text, TTS_MAX_CHARS):
            resp = self._http.post(
                TTS_URL,
                json={
                    "text": chunk,
                    "language_code": self.tts_language,
                    "model": self.tts_model,
                    "speaker": self.tts_speaker,
                    "output_audio_codec": "mp3",
                    "enable_preprocessing": True,
                },
            )
            if resp.status_code != 200:
                raise VoiceError(f"Sarvam TTS HTTP {resp.status_code}")
            audio += b"".join(base64.b64decode(a) for a in resp.json().get("audios", []))
        return audio


def split_text(text: str, limit: int) -> list[str]:
    """Split on sentence ends so each chunk fits the TTS limit."""
    text = text.strip()
    if len(text) <= limit:
        return [text] if text else []
    chunks, current = [], ""
    for sentence in text.replace("\n", " ").split(". "):
        piece = (sentence + ". ") if not sentence.endswith(".") else sentence + " "
        if len(current) + len(piece) > limit and current:
            chunks.append(current.strip())
            current = ""
        while len(piece) > limit:
            chunks.append(piece[:limit])
            piece = piece[limit:]
        current += piece
    if current.strip():
        chunks.append(current.strip())
    return chunks
