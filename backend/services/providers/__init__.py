"""Provider clients for the multilingual AI fallback system.

Each provider module (sarvam, gemini, groq) exposes plain functions for the
capabilities it supports (stt / llm / tts). The orchestrator chains them with
sequential fallback — providers are never called in parallel:

    STT: Sarvam -> Groq Whisper -> Gemini
    LLM: Groq -> Gemini
    TTS: Sarvam -> Gemini

All API keys live in backend/.env; nothing here is exposed to the frontend.
"""
from pathlib import Path
from dotenv import load_dotenv

# Ensure backend/.env is loaded before any provider module reads os.getenv(),
# regardless of the process working directory.
load_dotenv(Path(__file__).resolve().parents[2] / ".env")
load_dotenv()
