"""OpenRouter adapter. Optional attribution headers identify the application to OpenRouter."""
from providers.openai_style import OpenAIStyleProvider

NAME = "openrouter"
DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
APP_TITLE = "Loom"


def build(api_key: str, base_url: str = DEFAULT_BASE_URL, **options) -> OpenAIStyleProvider:
    headers = {"X-Title": APP_TITLE, **(options.pop("extra_headers", None) or {})}
    return OpenAIStyleProvider(NAME, base_url or DEFAULT_BASE_URL, api_key, extra_headers=headers, **options)
