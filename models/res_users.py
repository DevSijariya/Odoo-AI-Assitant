from odoo import fields, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    ai_chat_provider_id = fields.Many2one(
        'ai.provider', string='AI Chat Provider', ondelete='set null',
        groups='ai_assistant.group_ai_user')
