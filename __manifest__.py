{
    'name': 'KIVI',
    'version': '18.0.1.1.0',
    'category': 'Productivity',
    'summary': 'AI assistant for Odoo with pluggable LLM providers (Claude, OpenAI, Ollama, ...)',
    'description': """
KIVI — Knowledge Integration & Virtual Intelligence
===================================================
Foundation for an AI assistant that automates tasks in Odoo.

* Provider layer: connect Claude (Anthropic), OpenAI, Ollama or any
  OpenAI-compatible endpoint (Groq, Mistral, LM Studio, vLLM, ...).
* Normalised chat + tool-calling interface, so the assistant logic never
  depends on a specific vendor.
* Search tool calling: expose chosen Odoo models/fields to the LLM, run as the current user.
* env['ai.assistant'].ask(prompt): agent loop (LLM <-> tools).
    """,
    'author': 'Sanskar',
    'license': 'LGPL-3',
    'depends': ['base', 'mail', 'sale'],
    'external_dependencies': {'python': ['requests']},
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/ai_provider_data.xml',
        'data/ai_tool_data.xml',
        'views/ai_provider_views.xml',
        'views/ai_tool_views.xml',
        'views/ai_action_log_views.xml',
        'views/menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'ai_assistant/static/src/chat/chat.js',
            'ai_assistant/static/src/chat/chat.xml',
            'ai_assistant/static/src/chat/chat.scss',
            'ai_assistant/static/src/systray/systray.js',
            'ai_assistant/static/src/systray/systray.xml',
        ],
    },
    'application': True,
    'installable': True,
}
