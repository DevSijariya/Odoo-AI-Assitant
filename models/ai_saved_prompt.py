from odoo import fields, models


class AISavedPrompt(models.Model):
    """A prompt the user wants to reuse. Private to its owner."""
    _name = 'ai.saved.prompt'
    _description = 'AI Saved Prompt'
    _order = 'id desc'

    name = fields.Char(required=True)
    prompt = fields.Text(required=True)
    user_id = fields.Many2one(
        'res.users', required=True, default=lambda self: self.env.user,
        index=True, ondelete='cascade')
