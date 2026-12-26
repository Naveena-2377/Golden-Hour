"""Provider adapters behind protocols (M1-05). Owner: M1. Real adapters are disabled by default."""
from core_v2.providers.base import (
    ENABLE_REAL_LLM_ENV,
    ENABLE_REAL_VOICE_ENV,
    ExtractionRequest,
    ExtractionResult,
    LLMExtractor,
    SpeechToText,
    StaleRevision,
    TextToSpeech,
    TranscriptEvent,
    check_revision,
)
from core_v2.providers.llm import (
    AnthropicLLMExtractor,
    InvalidModelOutput,
    validate_extraction_output,
)
from core_v2.providers.mock import MockLLMExtractor, MockSTT, MockTTS
from core_v2.providers.stt import SarvamSTT
from core_v2.providers.tts import SarvamTTS  # kept for rollback; TTS now uses VakyamTTS
from core_v2.providers.tts_fallback import FallbackTTS
from core_v2.providers.vakyam_tts import VakyamTTS
from core_v2.providers.voice import LiveVoiceService

__all__ = [
    "ENABLE_REAL_LLM_ENV",
    "ENABLE_REAL_VOICE_ENV",
    "AnthropicLLMExtractor",
    "ExtractionRequest",
    "ExtractionResult",
    "InvalidModelOutput",
    "LLMExtractor",
    "LiveVoiceService",
    "MockLLMExtractor",
    "MockSTT",
    "MockTTS",
    "SarvamSTT",
    "SarvamTTS",
    "VakyamTTS",
    "FallbackTTS",
    "SpeechToText",
    "StaleRevision",
    "TextToSpeech",
    "TranscriptEvent",
    "check_revision",
    "validate_extraction_output",
]
