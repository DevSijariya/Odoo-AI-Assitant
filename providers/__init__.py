from . import base, registry
# importing the adapters registers them; add new adapter modules here
from . import anthropic, openai, ollama, openai_compatible  # noqa: F401
