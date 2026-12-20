from odoo import api, models, _
from odoo.exceptions import AccessError, UserError

SYSTEM_PROMPT = (
    'You are an assistant inside Odoo. When the user asks about data in Odoo, '
    'use the provided search tools instead of guessing. '
    'If a search returns nothing, say so. Be concise.'
)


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
    def list_chat_history(self):
        conversations = self.env['ai.chat.conversation'].search(
            [('user_id', '=', self.env.uid)], limit=50)
        return [{
            'id': chat.id,
            'name': chat.name,
            'provider_id': chat.provider_id.id,
            'write_date': chat.write_date,
        } for chat in conversations]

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
            'messages': [{'role': msg.role, 'content': msg.content}
                         for msg in chat.message_ids],
        }

    @api.model
    def ask(self, prompt, provider_id=None, conversation_id=None,
            system_prompt=None, max_steps=5):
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
        if not chat:
            chat = Chat.create({
                'name': prompt[:80], 'user_id': self.env.uid, 'provider_id': provider.id,
            })
        else:
            chat.write({'provider_id': provider.id})

        tools = self.env['ai.tool'].search([('active', '=', True)])
        by_name = {t.name: t for t in tools}
        specs = [t._to_llm_spec() for t in tools] or None

        messages = [{'role': 'system', 'content': system_prompt or SYSTEM_PROMPT}]
        previous = chat.message_ids.sorted('id')[-20:]
        messages.extend({'role': msg.role, 'content': msg.content} for msg in previous)
        messages.append({'role': 'user', 'content': prompt})
        self.env['ai.chat.message'].create({
            'conversation_id': chat.id, 'role': 'user', 'content': prompt,
        })

        for _step in range(max_steps):
            resp = provider._call_llm(messages, tools=specs)
            if not resp.tool_calls:
                self.env['ai.chat.message'].create({
                    'conversation_id': chat.id, 'role': 'assistant',
                    'content': resp.content or '',
                })
                return {'conversation_id': chat.id, 'answer': resp.content or ''}
            messages.append({'role': 'assistant', 'content': resp.content,
                             'tool_calls': resp.tool_calls})
            for call in resp.tool_calls:
                tool = by_name.get(call['name'])
                output = (tool.execute(call['arguments']) if tool
                          else '{"error": "Unknown tool %s"}' % call['name'])
                messages.append({'role': 'tool', 'tool_call_id': call['id'], 'content': output})

        # step limit hit: ask for a final answer without tools
        answer = provider._call_llm(messages).content
        self.env['ai.chat.message'].create({
            'conversation_id': chat.id, 'role': 'assistant', 'content': answer or '',
        })
        return {'conversation_id': chat.id, 'answer': answer or ''}

