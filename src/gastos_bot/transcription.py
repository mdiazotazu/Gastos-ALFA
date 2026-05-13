from __future__ import annotations

from pathlib import Path

def transcribe_audio_openai(audio_path: Path, api_key: str, model: str, language: str = "es") -> str:
    try:
        from openai import OpenAI
    except Exception as exc:  # pragma: no cover
        raise RuntimeError("No pude cargar la librería de OpenAI.") from exc

    client = OpenAI(api_key=api_key)

    try:
        with audio_path.open("rb") as audio_file:
            response = client.audio.transcriptions.create(
                model=model,
                file=audio_file,
                language=language,
            )
    except Exception as exc:
        raise RuntimeError(f"OpenAI falló al transcribir el audio: {exc}") from exc

    transcript = str(getattr(response, "text", "") or "").strip()
    if not transcript:
        raise RuntimeError("OpenAI no devolvió texto de transcripción.")
    return transcript
