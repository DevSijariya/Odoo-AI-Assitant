from .base import BaseLLMAdapter, LLMResponse
from .registry import register


@register
class AnthropicAdapter(BaseLLMAdapter):
    code = 'anthropic'
    label = 'Anthropic (Claude)'
    default_base_url = 'https://api.anthropic.com'
    api_version = '2023-06-01'

    def _headers(self):
        h = super()._headers()
        h.update({'x-api-key': self.api_key or '', 'anthropic-version': self.api_version})
        return h

    def list_models(self):
        data = self._request('GET', '/v1/models?limit=100')
        return [m['id'] for m in data.get('data', [])]

    # --- normalised -> Anthropic -------------------------------------------
    def _convert_messages(self, messages):
        system_parts, out = [], []
        for m in messages:
            role = m['role']
            if role == 'system':
                system_parts.append(m.get('content') or '')
            elif role == 'tool':
                block = {'type': 'tool_result', 'tool_use_id': m['tool_call_id'],
                         'content': m.get('content') or ''}
                if out and out[-1]['role'] == 'user' and isinstance(out[-1]['content'], list):
                    out[-1]['content'].append(block)   # merge parallel tool results
                else:
                    out.append({'role': 'user', 'content': [block]})
            elif role == 'assistant' and m.get('tool_calls'):
                blocks = []
                if m.get('content'):
                    blocks.append({'type': 'text', 'text': m['content']})
                for tc in m['tool_calls']:
                    blocks.append({'type': 'tool_use', 'id': tc['id'],
                                   'name': tc['name'], 'input': tc.get('arguments') or {}})
                out.append({'role': 'assistant', 'content': blocks})
            else:
                out.append({'role': role, 'content': m.get('content') or ''})
        return '\n\n'.join(p for p in system_parts if p), out

    def chat(self, messages, model, tools=None, temperature=None, max_tokens=None, **kwargs):
        system, msgs = self._convert_messages(messages)
        payload = {'model': model, 'messages': msgs, 'max_tokens': max_tokens or 2048}
        if system:
            payload['system'] = system
        if temperature is not None:
            payload['temperature'] = temperature
        if tools:
            payload['tools'] = [{'name': t['name'], 'description': t.get('description', ''),
                                 'input_schema': t['parameters']} for t in tools]
        data = self._request('POST', '/v1/messages', payload)
        text, calls = [], []
        for block in data.get('content', []):
            if block['type'] == 'text':
                text.append(block['text'])
            elif block['type'] == 'tool_use':
                calls.append({'id': block['id'], 'name': block['name'], 'arguments': block['input']})
        usage = data.get('usage', {})
        return LLMResponse(
            content=''.join(text), tool_calls=calls,
            usage={'prompt_tokens': usage.get('input_tokens', 0),
                   'completion_tokens': usage.get('output_tokens', 0)},
            finish_reason=data.get('stop_reason', ''), raw=data)
