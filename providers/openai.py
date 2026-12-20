import json

from .base import BaseLLMAdapter, LLMResponse
from .registry import register


@register
class OpenAIAdapter(BaseLLMAdapter):
    code = 'openai'
    label = 'OpenAI (GPT)'
    default_base_url = 'https://api.openai.com/v1'
    max_tokens_param = 'max_completion_tokens'

    def _headers(self):
        h = super()._headers()
        if self.api_key:
            h['Authorization'] = f'Bearer {self.api_key}'
        return h

    def list_models(self):
        data = self._request('GET', '/models')
        return sorted(m['id'] for m in data.get('data', []))

    def _convert_messages(self, messages):
        out = []
        for m in messages:
            if m['role'] == 'assistant' and m.get('tool_calls'):
                out.append({
                    'role': 'assistant', 'content': m.get('content') or None,
                    'tool_calls': [{'id': tc['id'], 'type': 'function', 'function': {
                        'name': tc['name'],
                        'arguments': json.dumps(tc.get('arguments') or {})}}
                        for tc in m['tool_calls']]})
            elif m['role'] == 'tool':
                out.append({'role': 'tool', 'tool_call_id': m['tool_call_id'],
                            'content': m.get('content') or ''})
            else:
                out.append({'role': m['role'], 'content': m.get('content') or ''})
        return out

    def chat(self, messages, model, tools=None, temperature=None, max_tokens=None, **kwargs):
        payload = {'model': model, 'messages': self._convert_messages(messages)}
        if temperature is not None:
            payload['temperature'] = temperature
        if max_tokens:
            payload[self.max_tokens_param] = max_tokens
        if tools:
            payload['tools'] = [{'type': 'function', 'function': {
                'name': t['name'], 'description': t.get('description', ''),
                'parameters': t['parameters']}} for t in tools]
        data = self._request('POST', '/chat/completions', payload)
        choice = data['choices'][0]
        msg = choice['message']
        calls = []
        for tc in msg.get('tool_calls') or []:
            try:
                args = json.loads(tc['function'].get('arguments') or '{}')
            except ValueError:
                args = {}
            calls.append({'id': tc['id'], 'name': tc['function']['name'], 'arguments': args})
        usage = data.get('usage', {})
        return LLMResponse(
            content=msg.get('content') or '', tool_calls=calls,
            usage={'prompt_tokens': usage.get('prompt_tokens', 0),
                   'completion_tokens': usage.get('completion_tokens', 0)},
            finish_reason=choice.get('finish_reason', ''), raw=data)
