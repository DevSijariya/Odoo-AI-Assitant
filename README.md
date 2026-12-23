# KIVI — Knowledge Integration & Virtual Intelligence (Odoo 18)

```
ai_assistant/
├── providers/               # pure-Python LLM adapters (no Odoo imports)
│   ├── base.py              # BaseLLMAdapter, LLMResponse, LLMError (the contract)
│   ├── registry.py          # @register + dropdown selection
│   ├── anthropic.py / openai.py / ollama.py / openai_compatible.py
├── models/
│   ├── ai_provider.py       # connection config + _call_llm()
│   ├── ai_tool.py           # configured search, create, and update tools
│   └── ai_assistant.py      # ask(prompt): agent loop
├── views/ security/ data/
```

## Use (Odoo shell)
    env['ai.assistant'].ask('find contacts in Mumbai')

## Add a tool
AI Assistant > AI Tools > New: pick the model, choose Search records, Create a
record, or Update a record, then write a clear description. Search tools also
require selecting fields. All operations run as the current user, so Odoo access rights
and record rules apply. Search tools use their selected fields. Create tools
accept a non-empty `values` object; update tools accept one `record_id` and a
non-empty `values` object. Create and update can use any writable stored field
on the configured model without a manual field allow-list.

The chat's Thinking toggle controls model thinking independently of Odoo tool
calling. Tools remain available in either mode. Ollama receives the toggle as
its `think` request parameter; providers without a matching boolean control use
their normal adapter behavior.

## Add an LLM provider
Subclass `BaseLLMAdapter` in `providers/`, `@register` it, import it in
`providers/__init__.py`.

Chat conversations and messages are stored in Odoo per user. Users can reopen
their recent chats from the Chat screen; record rules keep other users' history
private.

## Chat UI (static/src/chat)
- `chat.xml` / `chat.js` / `chat.scss`: OWL client action `ai_assistant.chat`.
- Welcome cards and the "Available Actions" rail are built from the active `ai.tool` records
  (`ai.assistant.get_chat_context`), so they always match what KIVI can actually do.
- "Add Context" chips (company / user / database) are sent as flags; the server builds the text.
- Saved prompts live in `ai.saved.prompt` (private per user).
- Robot illustration: `static/src/img/kivi_bot.svg`.

## Confirmation, audit and record context
- Create, update, delete, business action and activity tools only queue the change.
  It runs after the user presses Confirm, with that user's access rights.
- Create/Update tools write only their Allowed Fields. Configure them on existing tools.
- Every tool call is in Configuration > Audit Log.
- The top bar wand button on a form opens KIVI with that record.
