import uuid

from .base import BaseLLMAdapter, LLMResponse
from .registry import register


@register
class OllamaAdapter(BaseLLMAdapter):
    code = 'ollama'
    label = 'Ollama (local)'
    default_base_url = 'http://localhost:11434'
    requires_api_key = False

    def _headers(self):
        h = super()._headers()
        if self.api_key:  # only needed behind a proxy / Ollama cloud
            h['Authorization'] = f'Bearer {self.api_key}'
        return h

    def list_models(self):
        data = self._request('GET', '/api/tags')
        return [m['name'] for m in data.get('models', [])]

    def _convert_messages(self, messages):
        out = []
        for m in messages:
            if m['role'] == 'assistant' and m.get('tool_calls'):
                out.append({'role': 'assistant', 'content': m.get('content') or '',
                            'tool_calls': [{'function': {
                                'name': tc['name'], 'arguments': tc.get('arguments') or {}}}
                                for tc in m['tool_calls']]})
            else:
                out.append({'role': m['role'], 'content': m.get('content') or ''})
        return out

    def chat(self, messages, model, tools=None, temperature=None, max_tokens=None,
             thinking=None, **kwargs):
        options = {}
        if temperature is not None:
            options['temperature'] = temperature
        if max_tokens:
            options['num_predict'] = max_tokens
        payload = {'model': model, 'messages': self._convert_messages(messages),
                   'stream': False, 'options': options}
        if thinking is not None:
            payload['think'] = bool(thinking)
        if tools:
            payload['tools'] = [{'type': 'function', 'function': {
                'name': t['name'], 'description': t.get('description', ''),
                'parameters': t['parameters']}} for t in tools]
        data = self._request('POST', '/api/chat', payload)
        msg = data.get('message', {})
        calls = [{'id': f'call_{uuid.uuid4().hex[:12]}',   # Ollama gives no call ids
                  'name': tc['function']['name'],
                  'arguments': tc['function'].get('arguments') or {}}
                 for tc in msg.get('tool_calls') or []]
        return LLMResponse(
            content=msg.get('content') or '', tool_calls=calls,
            usage={'prompt_tokens': data.get('prompt_eval_count', 0),
                   'completion_tokens': data.get('eval_count', 0)},
            finish_reason=data.get('done_reason', ''), raw=data)
