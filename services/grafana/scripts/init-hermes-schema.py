"""Prepare the InfluxDB columns used by the Hermes Activity dashboard."""

import json
import os
import urllib.error
import urllib.parse
import urllib.request
url = os.getenv("INFLUXDB_URL", "http://127.0.0.1:8181").rstrip("/")
database = os.getenv("INFLUXDB_HERMES_DATABASE", "hermes-logs")
token = os.environ["INFLUXDB_TOKEN"]


def request(path, method='GET', payload=None):
    req=urllib.request.Request(url + path,method=method,
        headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'},
        data=json.dumps(payload).encode() if payload else None)
    try:
        with urllib.request.urlopen(req,timeout=10) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f'{method} {path}: {exc.code} {exc.read().decode()}') from None

schema={
    'llm_turn': ('session_id turn_id platform','event user_message assistant_response','',''),
    'api_request': ('session_id api_request_id model provider status_code','event error_message','prompt_tokens completion_tokens total_tokens reasoning_tokens','api_duration_ms'),
    'tool_call': ('session_id tool_call_id tool_name status','event args result error_message','','duration_ms'),
    'session': ('session_id','event platform model','',''),
    'subagent': ('parent_session_id child_session_id child_subagent_id child_role status','event child_goal child_summary','','duration_ms'),
    'approval': ('session_id surface choice','event command description','',''),
}
params=urllib.parse.urlencode(dict(db=database,q="SELECT table_name,column_name FROM information_schema.columns WHERE table_name LIKE 'hermes_%'",format='json'))
present={}
for column in json.loads(request('/api/v3/query_sql?'+params)):
    present.setdefault(column['table_name'],set()).add(column['column_name'])
for suffix,(tags,strings,integers,floats) in schema.items():
    name='hermes_'+suffix
    columns=present.get(name,set())
    fields=[{'name':key,'type':kind} for kind, keys in [('utf8',strings),('int64',integers),('float64',floats)] for key in keys.split() if key not in columns]
    tags=[key for key in tags.split() if key not in columns]
    if tags or fields:
        request('/api/v3/configure/table','PATCH' if columns else 'POST',dict(db=database,table=name,tags=tags,fields=fields))
        print('Prepared',name)
