"""OpenAI adapter."""
from providers.openai_style import OpenAIStyleProvider

NAME = "openai"
DEFAULT_BASE_URL = "https://api.openai.com/v1"


def build(api_key: str, base_url: str = DEFAULT_BASE_URL, **options) -> OpenAIStyleProvider:
    return OpenAIStyleProvider(NAME, base_url or DEFAULT_BASE_URL, api_key, **options)
