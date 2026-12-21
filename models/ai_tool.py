import json
import re

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

ALLOWED_OPERATORS = ['=', '!=', 'ilike', 'not ilike', '=ilike', 'like', 'in', 'not in',
                     '>', '>=', '<', '<=']
HARD_LIMIT = 50


class AITool(models.Model):
    """One configured function the LLM may call on an Odoo model.

    Only the selected fields can be filtered on or returned. Searches run as the
    current user (no sudo), so access rights and record rules still apply.
    """
    _name = 'ai.tool'
    _description = 'AI Tool'
    _order = 'name'

    name = fields.Char(string='Tool Name', required=True,
                       help='Function name given to the LLM, e.g. search_partners '
                            '(letters, digits, underscore).')
    description = fields.Text(required=True, help='Tells the LLM when to use this tool.')
    active = fields.Boolean(default=True)
    operation = fields.Selection([
        ('search', 'Search records'), ('create', 'Create a record'),
        ('update', 'Update a record'),
    ], default='search', required=True)
    model_id = fields.Many2one('ir.model', string='Odoo Model', required=True, ondelete='cascade')
    field_ids = fields.Many2many(
        'ir.model.fields', string='Allowed Fields',
        domain="[('model_id', '=', model_id), ('store', '=', True)]",
        help='Fields used by Search tools. Create and Update tools use any writable model field.')
    default_limit = fields.Integer(default=10)

    _sql_constraints = [('name_uniq', 'unique(name)', 'Tool name must be unique.')]

    @api.constrains('name')
    def _check_name(self):
        for rec in self:
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', rec.name or ''):
                raise ValidationError(_('Tool name may only contain letters, digits, _ and -.'))

    @api.constrains('field_ids', 'model_id')
    def _check_fields(self):
        for rec in self:
            if rec.operation == 'search' and not rec.field_ids:
                raise ValidationError(_('Select at least one allowed field.'))
            if any(f.model_id != rec.model_id for f in rec.field_ids):
                raise ValidationError(_('All fields must belong to the selected model.'))

    # ------------------------------------------------------------------
    # Spec given to the LLM
    # ------------------------------------------------------------------
    def _to_llm_spec(self):
        self.ensure_one()
        rec = self.sudo()
        names = ', '.join(rec.field_ids.mapped('name'))
        parameters = {
            'type': 'object',
            'properties': {
                'conditions': {
                    'type': 'array',
                    'description': (
                        f'Filters, combined with AND. Allowed fields: {names}. '
                        f'Allowed operators: {", ".join(ALLOWED_OPERATORS)}. '
                        'Use ilike for partial text matches. Omit to list records.'),
                    'items': {
                        'type': 'object',
                        'properties': {
                            'field': {'type': 'string'},
                            'operator': {'type': 'string'},
                            'value': {'description': 'string, number, boolean or list (for in)'},
                        },
                        'required': ['field', 'operator', 'value'],
                    },
                },
                'limit': {'type': 'integer',
                          'description': f'Max records (default {rec.default_limit}, max {HARD_LIMIT}).'},
                'order': {'type': 'string',
                          'description': 'Optional, e.g. "name asc". Must use an allowed field.'},
            },
        }
        if rec.operation == 'create':
            parameters = {
                'type': 'object',
                'properties': {
                    'values': {
                        'type': 'object',
                        'description': (
                            f'Values for a new {rec.model_id.name}. Use any writable field '
                            'supported by this Odoo model.'),
                        'additionalProperties': True,
                        'minProperties': 1,
                    },
                },
                'required': ['values'],
            }
        elif rec.operation == 'update':
            parameters = {
                'type': 'object',
                'properties': {
                    'record_id': {'type': 'integer', 'description': 'ID of the record to update.'},
                    'values': {
                        'type': 'object',
                        'description': (
                            f'Values to set on this {rec.model_id.name}. Use any writable '
                            'field supported by this Odoo model.'),
                        'additionalProperties': True,
                        'minProperties': 1,
                    },
                },
                'required': ['record_id', 'values'],
            }
        return {
            'name': rec.name,
            'description': rec.description,
            'parameters': parameters,
        }

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------
    def execute(self, arguments):
        """Run the tool; always returns a JSON string (errors included) so the
        LLM can read the problem and retry."""
        self.ensure_one()
        try:
            with self.env.cr.savepoint():
                if self.operation == 'create':
                    result = self._run_create(arguments or {})
                elif self.operation == 'update':
                    result = self._run_update(arguments or {})
                else:
                    result = self._run_search(arguments or {})
        except Exception as e:  # noqa: BLE001 - report any failure back to the LLM
            result = {'error': str(e)}
        return json.dumps(result, default=str, ensure_ascii=False)

    def _run_search(self, args):
        rec = self.sudo()                                    # metadata only
        allowed = set(rec.field_ids.mapped('name'))
        Model = self.env[rec.model_id.model]                 # data access as current user

        domain = []
        for cond in args.get('conditions') or []:
            field, op, value = cond.get('field'), cond.get('operator'), cond.get('value')
            if field not in allowed:
                raise ValueError(f'Field "{field}" is not allowed. Allowed: {sorted(allowed)}')
            if op not in ALLOWED_OPERATORS:
                raise ValueError(f'Operator "{op}" is not allowed. Allowed: {ALLOWED_OPERATORS}')
            if op in ('in', 'not in') and not isinstance(value, list):
                value = [value]
            domain.append((field, op, value))

        try:
            limit = int(args.get('limit') or rec.default_limit)
        except (TypeError, ValueError):
            limit = rec.default_limit
        limit = max(1, min(limit, HARD_LIMIT))

        order = None
        m = re.fullmatch(r'\s*(\w+)(?:\s+(asc|desc))?\s*', args.get('order') or '', re.I)
        if m and m.group(1) in allowed:
            order = f'{m.group(1)} {m.group(2) or "asc"}'

        records = Model.search_read(domain, fields=sorted(allowed), limit=limit, order=order)
        return {'count': len(records), 'records': records}

    def _run_update(self, args):
        rec = self.sudo()  # configuration metadata only
        record_id = args.get('record_id')
        values = args.get('values')
        if isinstance(record_id, bool) or not isinstance(record_id, int) or record_id <= 0:
            raise ValueError('record_id must be a positive integer.')
        if not isinstance(values, dict) or not values:
            raise ValueError('values must be a non-empty object.')

        Model = self.env[rec.model_id.model]
        for name in values:
            field = Model._fields.get(name)
            if (not field or name == 'id' or not field.store or field.readonly
                    or field.compute and not field.inverse):
                raise ValueError(f'Field "{name}" is not writable.')
        record = Model.browse(record_id).exists()
        if not record:
            raise ValueError(f'Record {record_id} was not found.')
        record.write(values)
        return {'updated': True, 'id': record.id, 'model': rec.model_id.model,
                'values': record.read(list(values))[0]}

    def _run_create(self, args):
        rec = self.sudo()  # configuration metadata only
        values = args.get('values')
        if not isinstance(values, dict) or not values:
            raise ValueError('values must be a non-empty object.')

        Model = self.env[rec.model_id.model]
        for name in values:
            field = Model._fields.get(name)
            if (not field or name == 'id' or not field.store or field.readonly
                    or field.compute and not field.inverse):
                raise ValueError(f'Field "{name}" is not writable.')
        record = Model.create(values)
        return {'created': True, 'id': record.id, 'model': rec.model_id.model,
                'values': record.read(list(values))[0]}
