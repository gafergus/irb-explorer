"""LLM provider adapters — see base.py for the Protocol."""

from .anthropic_p import AnthropicProvider
from .base import Provider, ProviderName, ProviderResult
from .openai_p import OpenAIProvider

__all__ = [
    "AnthropicProvider",
    "OpenAIProvider",
    "Provider",
    "ProviderName",
    "ProviderResult",
]
