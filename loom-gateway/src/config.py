"""Gateway configuration from the environment. This is the only gateway module that reads it."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Model routing settings. Provider credentials are never read here."""

    model_config = SettingsConfigDict(env_prefix="LOOM_", extra="ignore")

    # Primary orchestrator and vision model: Nemotron through the NVIDIA API. Empty means not configured.
    nvidia_model: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    nvidia_vision_model: str = ""
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    # Optional OpenRouter model routing (e.g. baidu/ernie-5.5). Empty means not registered by default.
    openrouter_model: str = ""
    openrouter_vision_model: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    # Fallback: a local Ollama on the host. The vision fallback is used only when one is named.
    ollama_url: str = "http://ollama:11434"
    ollama_model: str = "qwen2.5:7b"
    ollama_vision_model: str = ""
    # loom-api, and the narrow service token that lets the gateway resolve pool credentials and meter usage.
    # Empty token means no remote credential is ever resolved, so only Ollama serves calls.
    api_url: str = "http://loom-api:8000"
    gateway_token: str = ""
    # Base secret that verifies agent Session_Tokens (same derivation as loom-api). Empty accepts only the service token.
    signing_key: str = ""
    # Seconds between background health probes of unhealthy and local models. 0 turns the loop off.
    health_interval_seconds: float = 30.0


settings = Settings()
