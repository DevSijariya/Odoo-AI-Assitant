from odoo import fields, models


class AIActionLog(models.Model):
    """Audit trail of every tool call. Write operations start as 'pending'
    and only run after the requesting user confirms them.

    Users have read access only: rows are written by the server with sudo().
    """
    _name = 'ai.action.log'
    _description = 'AI Action Log'
    _order = 'id desc'
    _rec_name = 'tool_name'

    user_id = fields.Many2one('res.users', required=True, index=True, readonly=True)
    company_id = fields.Many2one('res.company', readonly=True)
    conversation_id = fields.Many2one('ai.chat.conversation', ondelete='set null', readonly=True)
    tool_id = fields.Many2one('ai.tool', ondelete='set null', readonly=True)
    tool_name = fields.Char(readonly=True)
    operation = fields.Char(readonly=True)
    res_model = fields.Char(readonly=True)
    prompt = fields.Text(readonly=True)
    arguments = fields.Text(readonly=True)
    preview = fields.Text(readonly=True)
    result = fields.Text(readonly=True)
    state = fields.Selection([
        ('pending', 'Waiting for confirmation'), ('done', 'Done'),
        ('failed', 'Failed'), ('cancelled', 'Cancelled'),
    ], default='done', required=True, readonly=True, index=True)
