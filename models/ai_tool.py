import json
import re

from odoo import api, Command, fields, models, _
from odoo.exceptions import ValidationError

ALLOWED_OPERATORS = ['=', '!=', 'ilike', 'not ilike', '=ilike', 'like', 'in', 'not in',
                     '>', '>=', '<', '<=']
HARD_LIMIT = 50
WRITE_OPERATIONS = ('create', 'update', 'delete', 'action', 'activity')
AGGREGATORS = ('sum', 'avg', 'min', 'max', 'count_distinct')
GRANULARITY = ('day', 'week', 'month', 'quarter', 'year')
# Never writable through the assistant, whatever a tool is configured with.
BLOCKED_PREFIXES = ('ir.', 'res.users', 'res.groups', 'ai.', 'base.')
BLOCKED_METHODS = ('create', 'write', 'unlink', 'copy', 'sudo', 'browse', 'search',
                   'read', 'load', 'export_data', 'with_user', 'with_context', 'with_env')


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
        ('search', 'Search records'), ('aggregate', 'Totals and grouping'),
        ('create', 'Create a record'), ('update', 'Update a record'),
        ('delete', 'Delete a record'), ('action', 'Run a business action'),
        ('activity', 'Schedule an activity'),
    ], default='search', required=True)
    model_id = fields.Many2one('ir.model', string='Odoo Model', required=True, ondelete='cascade')
    field_ids = fields.Many2many(
        'ir.model.fields', string='Allowed Fields',
        domain="[('model_id', '=', model_id)]",
        help='Search/Totals: fields that can be read and filtered. '
             'Create/Update: the only fields that can be written.')
    method_name = fields.Char(
        help='Business action only. A public method without arguments, e.g. action_confirm.')
    default_limit = fields.Integer(default=10)

    _sql_constraints = [('name_uniq', 'unique(name)', 'Tool name must be unique.')]

    @api.constrains('name')
    def _check_name(self):
        for rec in self:
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', rec.name or ''):
                raise ValidationError(_('Tool name may only contain letters, digits, _ and -.'))

    @api.constrains('field_ids', 'model_id', 'operation', 'method_name')
    def _check_configuration(self):
        for rec in self:
            if rec.operation in ('search', 'aggregate', 'create', 'update') and not rec.field_ids:
                raise ValidationError(_('Select at least one allowed field.'))
            if any(f.model_id != rec.model_id for f in rec.field_ids):
                raise ValidationError(_('All fields must belong to the selected model.'))
            model = rec.sudo().model_id.model
            if rec.operation in WRITE_OPERATIONS and model.startswith(BLOCKED_PREFIXES):
                raise ValidationError(_('The assistant cannot modify %s.', model))
            if rec.operation == 'action':
                method = rec.method_name or ''
                if (not re.fullmatch(r'[a-z][a-z0-9_]*', method) or method in BLOCKED_METHODS
                        or not callable(getattr(self.env.get(model), method, None))):
                    raise ValidationError(_('Enter a valid public method of %s.', model))

    # ------------------------------------------------------------------
    # Spec given to the LLM
    # ------------------------------------------------------------------
    def _field_schema(self, field, create=False, nested=False):
        info = field.get_description(self.env, ['type', 'string', 'selection', 'relation', 'required'])
        kind, label = info['type'], info['string']
        types = {'integer': 'integer', 'float': 'number', 'monetary': 'number',
                 'boolean': 'boolean'}
        schema = {'type': types.get(kind, 'string'), 'description': label}
        if kind == 'date':
            schema['description'] += ' (YYYY-MM-DD)'
        elif kind == 'datetime':
            schema['description'] += ' (YYYY-MM-DD HH:MM:SS, UTC)'
        elif kind == 'selection':
            schema['enum'] = [key for key, _label in info.get('selection') or []]
        elif kind == 'many2one':
            schema = {'type': 'integer',
                      'description': f'{label}: ID of a {info["relation"]} record. Search for it first.'}
        elif kind == 'many2many':
            schema = {'type': 'array', 'items': {'type': 'integer'},
                      'description': f'{label}: IDs of {info["relation"]} records.'}
        elif kind == 'one2many' and not nested:
            Line = self.env[info['relation']]
            common = ('name', 'product_id', 'product_uom_qty', 'quantity', 'price_unit')
            props = {
                name: self._field_schema(f, nested=True) for name, f in Line._fields.items()
                if name != field.inverse_name and f.store and not f.readonly
                and f.type != 'one2many' and name in common
            }
            schema = {'type': 'array', 'description': f'{label}: new lines.',
                      'items': {'type': 'object', 'properties': props}}
        return schema

    def _to_llm_spec(self):
        self.ensure_one()
        rec = self.sudo()
        Model = self.env[rec.model_id.model]
        names = sorted(rec.field_ids.mapped('name'))
        record_id = {'type': 'integer', 'description': 'ID of the record. Search for it first.'}
        conditions = {
            'type': 'array',
            'description': (
                f'Filters, combined with AND. Allowed fields: {", ".join(names)}. '
                f'Allowed operators: {", ".join(ALLOWED_OPERATORS)}. '
                'Use ilike for partial text matches.'),
            'items': {
                'type': 'object',
                'properties': {
                    'field': {'type': 'string'},
                    'operator': {'type': 'string'},
                    'value': {'description': 'string, number, boolean or list (for in)'},
                },
                'required': ['field', 'operator', 'value'],
            },
        }
        properties, required = {}, []
        if rec.operation == 'search':
            properties = {
                'conditions': conditions,
                'limit': {'type': 'integer',
                          'description': f'Max records (default {rec.default_limit}, max {HARD_LIMIT}).'},
                'order': {'type': 'string', 'description': 'Optional, e.g. "name asc".'},
            }
        elif rec.operation == 'aggregate':
            properties = {
                'conditions': conditions,
                'group_by': {'type': 'array', 'items': {'type': 'string'}, 'description': (
                    f'Fields to group on ({", ".join(names)}). Dates accept a suffix, '
                    'e.g. date_order:month. Empty for one overall total.')},
                'measures': {'type': 'array', 'items': {'type': 'string'}, 'description': (
                    'e.g. amount_total:sum. A record count is always returned.')},
            }
        elif rec.operation in ('create', 'update'):
            create = rec.operation == 'create'
            props = {n: self._field_schema(Model._fields[n]) for n in names
                     if n in Model._fields and (create or Model._fields[n].type != 'one2many')}
            values = {'type': 'object', 'properties': props, 'additionalProperties': False}
            if create:
                values['required'] = [n for n in props if Model._fields[n].required
                                      and not Model._fields[n].compute
                                      and n not in Model.default_get([n])]
                properties, required = {'values': values}, ['values']
            else:
                properties = {'record_id': record_id, 'values': values}
                required = ['record_id', 'values']
        elif rec.operation == 'activity':
            properties = {
                'record_id': record_id,
                'summary': {'type': 'string'},
                'date_deadline': {'type': 'string', 'description': 'YYYY-MM-DD'},
                'note': {'type': 'string'},
            }
            required = ['record_id', 'summary', 'date_deadline']
        else:  # delete, action
            properties, required = {'record_id': record_id}, ['record_id']
        return {'name': rec.name, 'description': rec.description,
                'parameters': {'type': 'object', 'properties': properties, 'required': required}}

    # ------------------------------------------------------------------
    # Execution. All methods are private so they cannot be called over RPC.
    # Data is always accessed as the current user; sudo() is for metadata only.
    # ------------------------------------------------------------------
    def _is_write(self):
        return self.operation in WRITE_OPERATIONS

    def _run_read(self, args):
        self.ensure_one()
        if self.operation == 'aggregate':
            return self._run_aggregate(args)
        return self._run_search(args)

    def _build_domain(self, args, allowed):
        domain = []
        for cond in args.get('conditions') or []:
            field, op, value = cond.get('field'), cond.get('operator'), cond.get('value')
            if field not in allowed:
                raise ValueError(f'Field "{field}" is not allowed. Allowed: {sorted(allowed)}')
            if op not in ALLOWED_OPERATORS:
                raise ValueError(f'Operator "{op}" is not allowed.')
            if op in ('in', 'not in') and not isinstance(value, list):
                value = [value]
            domain.append((field, op, value))
        return domain

    def _run_search(self, args):
        rec = self.sudo()                                    # metadata only
        allowed = set(rec.field_ids.mapped('name'))
        Model = self.env[rec.model_id.model]                 # data access as current user

        domain = self._build_domain(args, allowed)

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
        return {'model': Model._name, 'count': len(records),
                'total_matching': Model.search_count(domain), 'records': records}

    def _run_aggregate(self, args):
        allowed = set(self.sudo().field_ids.mapped('name'))
        Model = self.env[self.sudo().model_id.model]
        domain = self._build_domain(args, allowed)
        group_by = args.get('group_by') or []
        measures = args.get('measures') or []
        for spec in group_by:
            name, _sep, part = spec.partition(':')
            if name not in allowed or (part and part not in GRANULARITY):
                raise ValueError(f'Cannot group by "{spec}".')
        for spec in measures:
            name, _sep, func = spec.partition(':')
            if name not in allowed or func not in AGGREGATORS:
                raise ValueError(f'Measure "{spec}" must be <allowed field>:<{"|".join(AGGREGATORS)}>.')
        Model.check_access('read')
        used = {s.partition(':')[0] for s in group_by + measures} | {d[0] for d in domain}
        Model.check_field_access_rights('read', list(used))
        rows = Model._read_group(domain, group_by, ['__count'] + measures, limit=HARD_LIMIT + 1)
        keys = group_by + ['count'] + measures
        result = [{
            key: value.display_name if isinstance(value, models.BaseModel) else value
            for key, value in zip(keys, row)
        } for row in rows[:HARD_LIMIT]]
        return {'groups': result, 'truncated': len(rows) > HARD_LIMIT}

    # ---- write operations --------------------------------------------
    def _prepare_write(self, args):
        """Validate a write request without changing anything.

        Returns (record, values, preview_text)."""
        self.ensure_one()
        rec = self.sudo()
        operation = rec.operation
        Model = self.env[rec.model_id.model]
        if Model._name.startswith(BLOCKED_PREFIXES):
            raise ValueError(f'The assistant cannot modify {Model._name}.')
        label = rec.model_id.name
        record = Model.browse()
        if operation != 'create':
            record_id = args.get('record_id')
            if isinstance(record_id, bool) or not isinstance(record_id, int) or record_id <= 0:
                raise ValueError('record_id must be a positive integer.')
            record = Model.browse(record_id).exists()
            if not record:
                raise ValueError(f'Record {record_id} was not found.')
        access = {'create': 'create', 'update': 'write', 'delete': 'unlink'}.get(operation, 'write')
        (record or Model).check_access(access)

        if operation in ('create', 'update'):
            values = args.get('values')
            if not isinstance(values, dict) or not values:
                raise ValueError('values must be a non-empty object.')
            allowed = set(rec.field_ids.mapped('name'))
            lines = [f'Create {label}' if operation == 'create'
                     else f'Update {label}: {record.display_name}']
            prepared = {}
            for name, value in values.items():
                field = Model._fields.get(name)
                if (name not in allowed or not field or name == 'id' or field.readonly
                        or field.compute and not field.inverse):
                    raise ValueError(f'Field "{name}" is not writable. Allowed: {sorted(allowed)}')
                prepared[name], shown = self._convert_value(field, value, operation)
                before = ''
                if operation == 'update':
                    old = record[name]
                    if isinstance(old, models.BaseModel):
                        old = ', '.join(old.mapped('display_name'))
                    before = f'{old} -> '
                lines.append(f'{field._description_string(self.env)}: {before}{shown}')
            return record, prepared, '\n'.join(lines)

        if operation == 'activity':
            if 'activity_ids' not in Model._fields:
                raise ValueError(f'{label} does not support activities.')
            values = {'summary': args.get('summary'), 'note': args.get('note') or '',
                      'date_deadline': fields.Date.to_date(args.get('date_deadline'))}
            if not values['summary'] or not values['date_deadline']:
                raise ValueError('summary and date_deadline are required.')
            preview = (f'Schedule activity on {record.display_name}\n{values["summary"]}\n'
                       f'Due: {values["date_deadline"]}\n{values["note"]}').strip()
            return record, values, preview

        verb = 'Delete' if operation == 'delete' else rec.name.replace('_', ' ').capitalize()
        return record, {}, f'{verb}: {label} "{record.display_name}" (ID {record.id})'

    def _convert_value(self, field, value, operation):
        """Return (value for the ORM, text shown to the user). Raw x2many
        commands from the model are never passed through."""
        if field.type in ('many2one', 'many2many'):
            ids = value if field.type == 'many2many' else [value] if value else []
            if not isinstance(ids, list) or any(type(i) is not int or i <= 0 for i in ids):
                raise ValueError(f'"{field.name}" needs record IDs.')
            found = self.env[field.comodel_name].browse(ids).exists()
            if len(found) != len(set(ids)):
                raise ValueError(f'"{field.name}": some records were not found.')
            shown = ', '.join(found.mapped('display_name'))
            if field.type == 'many2one':
                return (ids[0] if ids else False), shown
            return [Command.set(ids)], shown
        if field.type == 'one2many':
            if operation != 'create' or not isinstance(value, list):
                raise ValueError(f'"{field.name}" lines can only be added when creating.')
            commands, shown = [], []
            Line = self.env[field.comodel_name]
            allowed = ('name', 'product_id', 'product_uom_qty', 'quantity', 'price_unit')
            for line in value:
                if not isinstance(line, dict) or set(line) - set(allowed) or set(line) - set(Line._fields):
                    raise ValueError(f'Line fields allowed: {allowed}.')
                converted, texts = {}, []
                for key, item in line.items():
                    converted[key], text = self._convert_value(Line._fields[key], item, operation)
                    texts.append(f'{key}={text}')
                commands.append(Command.create(converted))
                shown.append('[' + ', '.join(texts) + ']')
            return commands, ' '.join(shown)
        return value, value

    def _run_write(self, args):
        """Execute a confirmed write. Validation is repeated on purpose."""
        record, values, _preview = self._prepare_write(args)
        rec = self.sudo()
        operation, Model = rec.operation, self.env[rec.model_id.model]
        note = ''
        if operation == 'create':
            record = Model.create(values)
        elif operation == 'update':
            record.write(values)
        elif operation == 'delete':
            name = record.display_name
            record.unlink()
            return {'message': f'Deleted {name}.', 'records': []}
        elif operation == 'activity':
            record.activity_schedule('mail.mail_activity_data_todo', user_id=self.env.uid, **values)
        else:
            outcome = getattr(record, rec.method_name)()
            if isinstance(outcome, dict) and outcome.get('res_model'):
                note = ' Odoo asks for more input: open the record to finish.'
        done = {'create': 'Created', 'update': 'Updated',
                'activity': 'Activity scheduled on', 'action': 'Action completed on'}[operation]
        return {'message': f'{done} {record.display_name}.{note}',
                'records': [{'model': record._name, 'id': record.id, 'name': record.display_name}]}
