from odoo import api, fields, models


class AIChatConversation(models.Model):
    _name = 'ai.chat.conversation'
    _description = 'AI Chat Conversation'
    _order = 'pinned desc, write_date desc, id desc'

    name = fields.Char(required=True, default='New chat')
    user_id = fields.Many2one(
        'res.users', required=True, default=lambda self: self.env.user, index=True,
        ondelete='cascade')
    provider_id = fields.Many2one('ai.provider', ondelete='set null')
    pinned = fields.Boolean(default=False, index=True)
    message_ids = fields.One2many('ai.chat.message', 'conversation_id')


class AIChatMessage(models.Model):
    _name = 'ai.chat.message'
    _description = 'AI Chat Message'
    _order = 'id'

    conversation_id = fields.Many2one(
        'ai.chat.conversation', required=True, index=True, ondelete='cascade')
    role = fields.Selection([('user', 'User'), ('assistant', 'Assistant')], required=True)
    content = fields.Text(required=True)
    records = fields.Json(help='Records touched by the tools, used for links and follow-ups.')
    prompt_tokens = fields.Integer()
    completion_tokens = fields.Integer()
