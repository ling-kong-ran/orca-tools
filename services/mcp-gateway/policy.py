"""Minimize the server-to-client surface. No opaque upstream MCP frames are forwarded."""
import json
import re
from remote_privacy import remote_json, remote_text, PRIVATE, PRIVATE_KEY

NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_-]{0,95}')
SAFE = {'status', 'state', 'ok', 'success', 'count', 'total', 'progress', 'index', 'id', 'job_id',
        'request_id', 'attempt', 'done', 'waiting', 'available', 'queued', 'running', 'pending',
        'width', 'height', 'bytes', 'sha256', 'page', 'has_more', 'next_offset', 'error_stage'}
STATES = {'ok', 'ready', 'queued', 'running', 'pending', 'success', 'succeeded', 'complete', 'completed',
          'failed', 'cancelled', 'unknown', 'busy', 'error', 'waiting', 'offline', 'online', 'idle'}


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def safe_name(name):
    return isinstance(name, str) and NAME.fullmatch(name) and remote_text(name) == name


def schema(value):
    """Keep constraints, omit annotations, examples, paths and default values."""
    if isinstance(value, list):
        return [schema(v) for v in value]
    if isinstance(value, str):
        if remote_text(value, True) != value or len(value) > 320:
            raise ValueError()
        return value
    if not isinstance(value, dict):
        return value
    result = {}
    for k, v in value.items():
        if k in ('description', 'examples', 'example', 'title', 'default', '$schema', '$id', '$comment'):
            continue
        if k in ('properties', '$defs', 'definitions', 'dependentSchemas', 'patternProperties'):
            fields = {}
            for field, prop in v.items():
                norm = re.sub('[^a-z0-9]', '', field.lower())
                if not safe_name(field) or norm in PRIVATE or PRIVATE_KEY.match(norm):
                    raise ValueError()
                fields[field] = schema(prop)
            result[k] = fields
        elif k in ('type', 'required', 'enum', 'items', 'additionalProperties', 'minimum', 'maximum',
                   'minLength', 'maxLength', 'minItems', 'maxItems', 'pattern', 'const', 'oneOf',
                   'anyOf', 'allOf', 'not', 'format', 'uniqueItems', 'exclusiveMinimum', 'exclusiveMaximum',
                   'multipleOf', 'additionalItems', 'if', 'then', 'else', 'prefixItems', 'maxProperties',
                   'minProperties', 'contains', 'dependentRequired'):
            result[k] = schema(v)
        elif k == '$ref' and isinstance(v, str) and v.startswith(('#/$defs/', '#/definitions/')):
            result[k] = schema(v)
        else:
            raise ValueError()
    return result


def public_tool(tool):
    name = tool['name']
    if not safe_name(name) or tool['inputSchema'].get('type') != 'object':
        raise ValueError()
    value = {'name': name, 'inputSchema': schema(tool['inputSchema'])}
    annotations = {key: v for key, v in tool.get('annotations', {}).items()
                   if key in ('readOnlyHint', 'destructiveHint', 'idempotentHint', 'openWorldHint') and type(v) is bool}
    if annotations:
        value['annotations'] = annotations
    if len(compact(value).encode()) > 16384:
        raise ValueError()
    return value


def summary(data):
    if not isinstance(data, dict):
        return {}
    result = {}
    for key, item in data.items():
        if key not in SAFE:
            continue
        if type(item) in (int, float, bool) or isinstance(item, str) and (
                item in STATES or re.fullmatch(r'[a-fA-F0-9]{8,64}|[a-fA-F0-9-]{36}', item)):
            result[key] = item
    return result


def message(text, error=False):
    return {'content': [{'type': 'text', 'text': text}], 'isError': error}


def result(value, detailed=False, budget=4096):
    if not isinstance(value, dict) or value.get('isError'):
        return message('Tool failed. Check the server locally before retrying.', True)
    # Prefer a single structured representation. Never copy _meta, attachments or traces.
    data = value.get('structuredContent')
    if data is None:
        parts = [p['text'] for p in value.get('content', []) if p.get('type') == 'text' and isinstance(p.get('text'), str)]
        text = '\n'.join(parts)
        try:
            data = json.loads(text)
        except ValueError:
            data = text
    if not detailed:
        data = summary(data)
    else:
        data = remote_json(data, resources=True, omit_images=True)
    if data in ({}, [], '', None):
        return message('Result withheld by server policy.')
    text = data if isinstance(data, str) else compact(data)
    if len(text.encode()) > budget:
        return message(compact({'limited': True, **summary(data)}))
    return message(text)
