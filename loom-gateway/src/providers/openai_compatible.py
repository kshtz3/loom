"""Generic OpenAI-compatible endpoint adapter (vLLM, LM Studio, LiteLLM and similar). The base URL is required."""
from providers.openai_style import OpenAIStyleProvider

NAME = "openai-compatible"


def build(base_url: str, api_key: str = "", name: str = NAME, **options) -> OpenAIStyleProvider:
    if not base_url:
        raise ValueError("an openai-compatible provider needs a base_url")
    return OpenAIStyleProvider(name, base_url, api_key, **options)
