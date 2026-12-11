"""Model providers."""

from typing import Optional

from .agy import AgyProvider
from .base import VisionProvider
from .gemini import GeminiProvider

# How the model is reached: an HTTP endpoint that speaks the Gemini protocol, or the Antigravity CLI.
BACKENDS = ("gemini", "agy")
BACKEND_NAMES = {"gemini": "Gemini", "agy": "Antigravity CLI"}


def create_provider(api_key: Optional[str], model_name: str, base_url: Optional[str] = None,
                    backend: str = "gemini") -> VisionProvider:
    """Create the provider for the chosen backend."""
    if backend == "agy":
        return AgyProvider(model_name=model_name)
    return GeminiProvider(api_key=api_key, model_name=model_name, base_url=base_url)


__all__ = ["BACKENDS", "BACKEND_NAMES", "VisionProvider", "GeminiProvider", "AgyProvider", "create_provider"]
