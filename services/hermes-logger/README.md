# hermes-logger

A [Hermes observer plugin](https://github.com/NousResearch/hermes-agent/tree/main/docs/observability) that writes structured telemetry to **InfluxDB** for every user prompt, LLM API call (including reasoning payloads), tool call, and final agent response.

## Measurements

| Measurement | What it captures |
|---|---|
| `hermes_session` | Session start / end / reset lifecycle |
| `hermes_llm_turn` | Per-turn **user prompt** (`turn_start`) and **final agent response** (`turn_end`) |
| `hermes_api_request` | Individual provider API attempts — timing, token usage, sanitized **request & response payloads**, extracted **reasoning** text |
| `hermes_tool_call` | Tool call start / end — name, **args**, **result**, duration, status |
| `hermes_subagent` | Delegated child-agent start / stop with goal and summary |
| `hermes_approval` | Dangerous-command approval requests and the user's response |

All measurements share common tag fields where applicable: `session_id`, `task_id`, `turn_id`, `model`, `provider`, `tool_name`, `status`. Every point is also tagged with `telemetry_schema_version` whenever Hermes supplies one (currently `hermes.observer.v1`).

## IFIM setup

This is a host-native Hermes observer plugin. On `ifim-linux` it writes
to the existing InfluxDB 3 server at `127.0.0.1:8181`, using a separate
`hermes-logs` database. The database is created on the first authorized
write when it does not already exist. The upstream plugin captures prompts,
responses, tool arguments and results, and provider payloads available to
the observer. Treat the database as sensitive.

From the deployment repository root, configure and link the plugin:

```bash
cd services/hermes-logger
install -m 600 .env.example .env
# Set INFLUXDB_TOKEN in .env to a token authorized to write to hermes-logs.
mkdir -p ~/.hermes/plugins
ln -s "$PWD" ~/.hermes/plugins/hermes-logger
hermes plugins enable hermes-logger
```

Managed Hermes installs the dependencies declared in `plugin.yaml` into
its runtime environment when enabling the plugin. On an unmanaged
installation, install `requirements.txt` with the Python that runs Hermes.
The plugin reads the `.env` beside its source files, including when loaded
through the symlink. The host environment can override those values.
`INFLUXDB_ORG` is supplied for the InfluxDB v2 client used by the plugin.
Check activation with `hermes plugins list`. After installing or changing
Python dependencies, restart the gateway with
`systemctl --user restart hermes-gateway` so it uses the prepared environment.
Use `hermes plugins disable hermes-logger` to disable collection.

Template source [PUDAP/hermes-logger at 044d7fe](https://github.com/PUDAP/hermes-logger/tree/044d7fe3ccd645497b55dccdd230ba533531a416).

## InfluxDB schema overview

Every point additionally carries a `telemetry_schema_version` tag when Hermes supplies one (see `InfluxWriter._emit`). It is omitted below for brevity.

### `hermes_session`

Written by `write_session_start` / `write_session_end` / `write_session_reset`.

```
event="start" (on_session_start)
  tags:   session_id
  fields: platform, model

event="end" (on_session_end)
  tags:   session_id, completed, interrupted
  fields: reason

event="reset" (on_session_reset)
  tags:   old_session_id, new_session_id
  fields: reason
```

### `hermes_llm_turn`

Written by `write_llm_turn_start` (`pre_llm_call`) / `write_llm_turn_end` (`post_llm_call`).

```
event="turn_start"
  tags:   session_id, turn_id, model, platform, is_first_turn, sender_id
  fields: user_message, history_length

event="turn_end"
  tags:   session_id, turn_id, model, platform
  fields: user_message, assistant_response, history_length
```

### `hermes_api_request`

Written by `write_api_request_start` (`pre_api_request`) / `write_api_request_end` (`post_api_request`) / `write_api_request_error` (`api_request_error`).

```
event="api_start"
  tags:   session_id, task_id, turn_id, api_request_id, model, provider, platform,
          api_mode, base_url
  fields: api_call_count, message_count, tool_count, approx_input_tokens,
          request_char_count, max_tokens, request_payload

event="api_end"
  tags:   session_id, task_id, turn_id, api_request_id, model, provider, platform,
          api_mode, base_url, finish_reason
  fields: api_duration_ms, message_count, response_model, prompt_tokens,
          completion_tokens, total_tokens, reasoning_tokens, usage_payload,
          assistant_content_chars, assistant_tool_call_count, response_payload,
          reasoning

event="api_error"
  tags:   session_id, task_id, turn_id, api_request_id, model, provider, platform,
          api_mode, base_url, status_code, retryable
  fields: api_duration_ms, retry_count, max_retries, reason, error_type,
          error_message, request_payload
```

`request_payload` / `response_payload` are the sanitized JSON payloads Hermes builds for the provider request/response. `reasoning` is the extracted chain-of-thought text from `assistant_message` (OpenAI `reasoning`, DeepSeek/Qwen `reasoning_content`, OpenRouter `reasoning_details`). Encrypted/redacted thinking blocks are omitted. `usage_payload` is the full raw `usage` object as JSON, in addition to the normalized numeric token fields (`prompt_tokens`, `completion_tokens`, `total_tokens`, `reasoning_tokens`).

Reasoning text is subject to `HERMES_LOGGER_MAX_TEXT_BYTES` like other text fields. The default is `0` (unlimited).

### `hermes_tool_call`

Written by `write_tool_start` (`pre_tool_call`) / `write_tool_end` (`post_tool_call`).

```
event="tool_start"
  tags:   session_id, task_id, turn_id, tool_call_id, tool_name, api_request_id
  fields: args

event="tool_end"
  tags:   session_id, task_id, turn_id, tool_call_id, tool_name, api_request_id,
          status, error_type
  fields: duration_ms, result, error_message
```

`status` is the observer-grade lifecycle outcome: `ok`, `error`, `blocked`, or `cancelled`.

### `hermes_subagent`

Written by `write_subagent_start` (`subagent_start`) / `write_subagent_stop` (`subagent_stop`).

```
event="subagent_start"
  tags:   parent_session_id, parent_subagent_id, child_session_id,
          child_subagent_id, child_role
  fields: parent_turn_id, child_goal

event="subagent_stop"
  tags:   parent_session_id, parent_subagent_id, child_session_id,
          child_subagent_id, child_role, status
  fields: duration_ms, child_summary
```

### `hermes_approval`

Written by `write_approval_request` (`pre_approval_request`) / `write_approval_response` (`post_approval_response`).

```
event="approval_request"
  tags:   session_id, task_id, turn_id, session_key, surface, pattern_key
  fields: command, description, pattern_keys

event="approval_response"
  tags:   session_id, task_id, turn_id, session_key, surface, pattern_key, choice
  fields: command, description, pattern_keys
```

`choice` reflects how the user resolved the prompt: `once`, `session`, `always`, `deny`, or `timeout`.

## Development tests

```bash
python -m pip install -r requirements-dev.txt
PYTHON_DOTENV_DISABLED=1 python -m pytest -q tests
```

Tests use the real InfluxDB client SDK against a temporary loopback HTTP server;
no database or deployment credentials are needed. They cover batch-size and
flush-interval delivery, shutdown flushing, and payload-safe write-error logging.

## Verify ingestion

In an authenticated InfluxDB SQL client connected to `hermes-logs`, run:

```sql
SELECT time, agent_id, event
FROM hermes_session
ORDER BY time DESC
LIMIT 10;
```

For end-to-end verification, send a benign prompt through Hermes CLI or the
configured messaging gateway. Check `hermes_llm_turn` for `turn_start` and
`turn_end` and `hermes_api_request` for the corresponding provider call and
token totals. The combined [IFIM Grafana dashboard](http://127.0.0.1:3000/d/ifim/ifim)
shows the same chat and token data.

If Hermes responds and the database stays empty, inspect the gateway
journal with `journalctl --user -u hermes-gateway`. An
`influxdb_client` import error means the gateway's managed environment
needs the manifest dependencies. Run `hermes plugins enable hermes-logger`
to prepare them, then restart the gateway.

See the [Hermes logger deployment record](../../deployment/records/2026-12-02-hermes-logger.md)
for live verification.
