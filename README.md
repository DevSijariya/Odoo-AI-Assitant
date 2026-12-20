# AI Assistant (Odoo 18) — skeleton

```
ai_assistant/
├── providers/               # pure-Python LLM adapters (no Odoo imports)
│   ├── base.py              # BaseLLMAdapter, LLMResponse, LLMError (the contract)
│   ├── registry.py          # @register + dropdown selection
│   ├── anthropic.py / openai.py / ollama.py / openai_compatible.py
├── models/
│   ├── ai_provider.py       # connection config + _call_llm()
│   ├── ai_tool.py           # search tools: model + allowed fields -> LLM function
│   └── ai_assistant.py      # ask(prompt): agent loop
├── views/ security/ data/
```

## Use (Odoo shell)
    env['ai.assistant'].ask('find contacts in Mumbai')

## Add a search tool
AI Assistant > Search Tools > New: pick the model, tick allowed fields, write a
clear description. Searches run as the current user (access rules apply).

## Add an LLM provider
Subclass `BaseLLMAdapter` in `providers/`, `@register` it, import it in
`providers/__init__.py`.

Chat conversations and messages are stored in Odoo per user. Users can reopen
their recent chats from the Chat screen; record rules keep other users' history
private.
