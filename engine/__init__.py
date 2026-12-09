"""ZhiYu MAR (Metacognitive Agentic Reasoning) Multimodal Fact-Checking Engine."""

from .config import MARConfig, get_config, update_runtime_config
from .mar_engine import MAREngine, VerificationRequest

__all__ = [
    "MARConfig",
    "MAREngine",
    "VerificationRequest",
    "get_config",
    "update_runtime_config",
]
