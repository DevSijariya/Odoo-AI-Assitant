"""Adapter registry. Other Odoo modules can add providers with:

    from odoo.addons.ai_assistant.providers.registry import register
    from odoo.addons.ai_assistant.providers.base import BaseLLMAdapter

    @register
    class MyAdapter(BaseLLMAdapter):
        code = 'my_llm'
        label = 'My LLM'
        ...
"""
ADAPTERS = {}


def register(cls):
    if not cls.code:
        raise ValueError('Adapter needs a `code`')
    ADAPTERS[cls.code] = cls
    return cls


def get_adapter_class(code):
    try:
        return ADAPTERS[code]
    except KeyError:
        raise KeyError(f'No LLM adapter registered for "{code}"')


def selection():
    return [(code, cls.label) for code, cls in ADAPTERS.items()]
