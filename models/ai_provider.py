from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError

from ..providers import registry
from ..providers.base import LLMError


class AIProvider(models.Model):
    _name = 'ai.provider'
    _description = 'AI / LLM Provider'
    _order = 'sequence, id'

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    provider_type = fields.Selection(
        selection=lambda self: registry.selection(), required=True)
    base_url = fields.Char(help="Leave empty to use the provider's default URL.")
    api_key = fields.Char(groups='ai_assistant.group_ai_manager')
    model_name = fields.Char(
        string='Model', help='Exact model id sent to the API, e.g. qwen3:4b')
    timeout = fields.Integer(default=300, help='HTTP timeout in seconds.')
    temperature = fields.Float(default=0.2)
    max_tokens = fields.Integer(default=2048)
    is_default = fields.Boolean(string='Default Provider')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)

    @api.constrains('is_default', 'company_id')
    def _check_single_default(self):
        for rec in self.filtered('is_default'):
            if self.search_count([('is_default', '=', True),
                                  ('company_id', '=', rec.company_id.id),
                                  ('id', '!=', rec.id)]):
                raise ValidationError(_('Only one default provider per company.'))

    @api.onchange('provider_type')
    def _onchange_provider_type(self):
        if self.provider_type:
            self.base_url = registry.get_adapter_class(self.provider_type).default_base_url

    # ------------------------------------------------------------------
    def _get_adapter(self):
        """sudo() so normal users can chat without being able to read the key."""
        self.ensure_one()
        rec = self.sudo()
        cls = registry.get_adapter_class(rec.provider_type)
        return cls(rec.base_url, api_key=rec.api_key, timeout=rec.timeout)

    @api.model
    def _get_default_provider(self):
        return (self.search([('is_default', '=', True),
                             ('company_id', 'in', [False, self.env.company.id])], limit=1)
                or self.search([], limit=1))

    def _call_llm(self, messages, model=None, tools=None, **kwargs):
        """Single entry point to any LLM. Returns an LLMResponse."""
        self.ensure_one()
        model_name = model or self.model_name
        if not model_name:
            raise UserError(_('Set a Model on provider "%s".', self.name))
        kwargs.setdefault('temperature', self.temperature)
        kwargs.setdefault('max_tokens', self.max_tokens)
        try:
            return self._get_adapter().chat(messages, model_name, tools=tools, **kwargs)
        except LLMError as e:
            raise UserError(str(e)) from e

    def action_test_connection(self):
        if not self.env.user.has_group('ai_assistant.group_ai_manager'):
            raise AccessError(_('Only AI managers can do this.'))
        self.ensure_one()
        try:
            found = self._get_adapter().test_connection()
        except LLMError as e:
            raise UserError(str(e)) from e
        return {'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {'title': _('Connection OK'),
                           'message': _('%s model(s) visible on the server.', len(found)),
                           'type': 'success', 'sticky': False}}
