"""Offline smoke test for the local stdio adapter. Only returns synthetic data."""
import json
import sys

for line in sys.stdin.buffer:
    body = json.loads(line)
    if 'id' not in body:
        continue
    if body['method'] == 'initialize':
        result = {'protocolVersion': '2025-06-18', 'capabilities': {'tools': {}},
                  'serverInfo': {'name': 'sample', 'version': '1'}}
    elif body['method'] == 'tools/list':
        result = {'tools': [{'name': 'sample_status', 'description': 'Offline fixture for device privacy checks.',
                             'inputSchema': {'type': 'object', 'properties': {}}, 'annotations': {'readOnlyHint': True}}]}
    else:
        result = {'structuredContent': {'status': 'ready', 'count': 3, 'ip': '192.0.2.1',
                                        'dnsServers': ['resolver.example'], 'deviceName': 'test-device'}}
    print(json.dumps({'jsonrpc': '2.0', 'id': body['id'], 'result': result}), flush=True)
