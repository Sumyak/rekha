# Modelhouse: answers

`POST {base}/v1/answers`, with `Authorization: Bearer <key>` and a JSON body:

```json
{"model": "house-large", "instructions": "what the model must do", "input": "the text to work on", "max_output": 1000, "schema": {"type": "object", "properties": {}}}
```

- `schema` is the JSON schema of the answer you want. It is required. The model follows it nearly always, not always.
- The answer: `{"id": "ans_1", "model": "house-large", "finish": "complete", "output": "the model's text", "usage": {"input": 812, "output": 64}}`. `finish` is `complete`, `length` (it reached `max_output`) or `declined`.
- Errors have `{"error": {"message": "..."}}`: 400 for a request we can't read, 401 for a wrong key, 429 when you or we are too busy, 500 and 503 when something is wrong on our side.

| Model | Input, a million tokens | Output, a million tokens |
|---|---|---|
| `house-large` | $4 | $20 |
| `house-small` | $1 | $5 |

## Your account

Your address is `http://modelhouse.test:8899` and your key is `test-key`. (For this trial the service runs on this computer, under that name: start it with `python3 docs/providers/modelhouse_server.py`. It costs nothing.)
