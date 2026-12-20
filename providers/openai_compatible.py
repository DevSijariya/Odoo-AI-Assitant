from .openai import OpenAIAdapter
from .registry import register


@register
class OpenAICompatibleAdapter(OpenAIAdapter):
    """Any server exposing the OpenAI chat-completions API:
    Groq, Mistral, Together, OpenRouter, LM Studio, vLLM, LocalAI, ..."""
    code = 'openai_compatible'
    label = 'OpenAI-compatible (custom URL)'
    default_base_url = 'http://localhost:1234/v1'
    requires_api_key = False
    max_tokens_param = 'max_tokens'
