from time import perf_counter

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError

KIVI_IDENTITY = (
    'Your name is KIVI, which stands for Knowledge Integration & Virtual Intelligence. '
    'You are the AI assistant inside Odoo. If the user asks your name, say KIVI.'
)
SYSTEM_PROMPT = (
    'When the user asks about data in Odoo, '
    'use the provided search tools instead of guessing. '
    'If a search returns nothing, say so. Be concise.'
)


CONTEXT_BUILDERS = {
    'company': lambda env: f'Current company: {env.company.name}.',
    'user': lambda env: f'Current user: {env.user.name}.',
    'database': lambda env: f'Active database: {env.cr.dbname}.',
}


class AIAssistant(models.AbstractModel):
    """Chat entry point with per-user conversation history."""
    _name = 'ai.assistant'
    _description = 'AI Assistant (agent loop)'

    @api.model
    def get_chat_provider(self):
        """Return this user's saved provider, falling back to the configured default."""
        provider = self.env.user.ai_chat_provider_id
        if not provider or not provider.active:
            provider = self.env['ai.provider']._get_default_provider()
        return provider.id if provider else False

    @api.model
    def set_chat_provider(self, provider_id):
        provider = self.env['ai.provider'].browse(provider_id).exists()
        if not provider or not provider.active:
            raise UserError(_('Choose an active AI provider.'))
        provider.check_access('read')
        self.env.user.sudo().write({'ai_chat_provider_id': provider.id})
        return True

    @api.model
    def get_chat_context(self):
        """Everything the chat UI needs besides providers: tools and role."""
        tools = self.env['ai.tool'].search([('active', '=', True)])
        return {
            'is_manager': self.env.user.has_group('ai_assistant.group_ai_manager'),
            'tools': [{
                'id': tool.id,
                'name': tool.name,
                'description': tool.description,
                'operation': tool.operation,
                'model': tool.sudo().model_id.model,
                'model_label': tool.sudo().model_id.name,
            } for tool in tools],
        }

    @api.model
    def list_chat_history(self):
        conversations = self.env['ai.chat.conversation'].search(
            [('user_id', '=', self.env.uid)], limit=50)
        return [{
            'id': chat.id,
            'name': chat.name,
            'provider_id': chat.provider_id.id,
            'write_date': chat.write_date,
            'pinned': chat.pinned,
        } for chat in conversations]

    @api.model
    def toggle_chat_pin(self, conversation_id):
        chat = self.env['ai.chat.conversation'].search([
            ('id', '=', conversation_id), ('user_id', '=', self.env.uid)], limit=1)
        if not chat:
            raise AccessError(_('This chat does not exist or is not available to you.'))
        chat.pinned = not chat.pinned
        return chat.pinned

    @api.model
    def delete_chat(self, conversation_id):
        chat = self.env['ai.chat.conversation'].search([
            ('id', '=', conversation_id), ('user_id', '=', self.env.uid)], limit=1)
        if not chat:
            raise AccessError(_('This chat does not exist or is not available to you.'))
        chat.unlink()
        return True

    @api.model
    def open_chat(self, conversation_id):
        chat = self.env['ai.chat.conversation'].search([
            ('id', '=', conversation_id), ('user_id', '=', self.env.uid)], limit=1)
        if not chat:
            raise AccessError(_('This chat does not exist or is not available to you.'))
        return {
            'id': chat.id,
            'name': chat.name,
            'provider_id': chat.provider_id.id,
            'messages': [{'role': msg.role, 'content': msg.content,
                          'create_date': fields.Datetime.to_string(msg.create_date)}
                         for msg in chat.message_ids],
        }

    @api.model
    def ask(self, prompt, provider_id=None, conversation_id=None,
            system_prompt=None, max_steps=5, thinking=False, context_flags=None):
        request_started = perf_counter()
        timings = []

        def record_timing(label, started):
            timings.append({
                'label': label,
                'duration_ms': round((perf_counter() - started) * 1000, 1),
            })

        stage_started = perf_counter()
        if not isinstance(prompt, str) or not prompt.strip():
            raise UserError(_('Enter a message first.'))
        prompt = prompt.strip()
        Chat = self.env['ai.chat.conversation']
        chat = Chat.search([('id', '=', conversation_id), ('user_id', '=', self.env.uid)], limit=1) \
            if conversation_id else Chat.browse()
        if conversation_id and not chat:
            raise AccessError(_('This chat does not exist or is not available to you.'))

        provider = self.env['ai.provider'].browse(provider_id).exists() if provider_id else False
        provider = provider or (chat.provider_id if chat else False)
        provider = provider or self.env['ai.provider']._get_default_provider()
        if not provider:
            raise UserError(_('No AI provider configured.'))
        provider.check_access('read')
        record_timing('Validate request and select provider', stage_started)

        stage_started = perf_counter()
        if not chat:
            chat = Chat.create({
                'name': prompt[:80], 'user_id': self.env.uid, 'provider_id': provider.id,
            })
        else:
            chat.write({'provider_id': provider.id})
        record_timing('Prepare conversation', stage_started)

        # Tool availability is independent of the model's thinking setting.
        stage_started = perf_counter()
        tools = self.env['ai.tool'].search([('active', '=', True)])
        by_name = {tool.name: tool for tool in tools}
        specs = [tool._to_llm_spec() for tool in tools] or None
        record_timing('Load tool definitions', stage_started)

        stage_started = perf_counter()
        effective_system_prompt = system_prompt or SYSTEM_PROMPT
        effective_system_prompt = f'{KIVI_IDENTITY} {effective_system_prompt}'
        # Context chips from the UI: only known keys, values are built server-side.
        context_lines = [CONTEXT_BUILDERS[key](self.env) for key in (context_flags or [])
                         if key in CONTEXT_BUILDERS]
        if context_lines:
            effective_system_prompt += ' ' + ' '.join(context_lines)
        messages = [{'role': 'system', 'content': effective_system_prompt}]
        # Keep the prompt compact for local models, where prompt evaluation can
        # take a meaningful part of the response time.
        previous = chat.message_ids.sorted('id')[-8:]
        messages.extend({'role': msg.role, 'content': msg.content} for msg in previous)
        messages.append({'role': 'user', 'content': prompt})
        self.env['ai.chat.message'].create({
            'conversation_id': chat.id, 'role': 'user', 'content': prompt,
        })
        record_timing('Build prompt and load chat history', stage_started)

        for _step in range(max_steps):
            # Bound generation for both normal replies and tool calls. Local
            # models can spend most of their time generating unused tokens.
            call_options = {'max_tokens': min(provider.max_tokens or 512, 512)}
            llm_started = perf_counter()
            resp = provider._call_llm(
                messages, tools=specs, thinking=thinking, **call_options)
            record_timing(f'LLM request {_step + 1} ({provider.provider_type})', llm_started)
            raw = resp.raw or {}
            if provider.provider_type == 'ollama' and isinstance(raw, dict):
                for key, label in (
                    ('load_duration', 'Ollama model load'),
                    ('prompt_eval_duration', 'Ollama prompt processing'),
                    ('eval_duration', 'Ollama token generation'),
                    ('total_duration', 'Ollama total'),
                ):
                    if raw.get(key) is not None:
                        timings.append({
                            'label': label,
                            'duration_ms': round(raw[key] / 1_000_000, 1),
                        })
            if not resp.tool_calls:
                stage_started = perf_counter()
                self.env['ai.chat.message'].create({
                    'conversation_id': chat.id, 'role': 'assistant',
                    'content': resp.content or '',
                })
                record_timing('Save reply', stage_started)
                record_timing('Total server processing', request_started)
                return {'conversation_id': chat.id, 'answer': resp.content or '', 'timings': timings}
            messages.append({'role': 'assistant', 'content': resp.content,
                             'tool_calls': resp.tool_calls})
            for call in resp.tool_calls:
                tool = by_name.get(call['name'])
                tool_started = perf_counter()
                output = (tool.execute(call['arguments']) if tool
                          else '{"error": "Unknown tool %s"}' % call['name'])
                record_timing(f'Tool execution: {call["name"]}', tool_started)
                messages.append({'role': 'tool', 'tool_call_id': call['id'], 'content': output})

        # step limit hit: ask for a final answer without tools
        llm_started = perf_counter()
        answer = provider._call_llm(
            messages, max_tokens=min(provider.max_tokens or 512, 512),
            thinking=thinking).content
        record_timing('Final LLM request (tools disabled)', llm_started)
        stage_started = perf_counter()
        self.env['ai.chat.message'].create({
            'conversation_id': chat.id, 'role': 'assistant', 'content': answer or '',
        })
        record_timing('Save reply', stage_started)
        record_timing('Total server processing', request_started)
        return {'conversation_id': chat.id, 'answer': answer or '', 'timings': timings}

