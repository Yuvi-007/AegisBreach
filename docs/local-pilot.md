# Local user test

Run both sibling repositories from their existing environments. Use only sample data. The pilot uses local Ollama and temporary audit and run history. Closing the servers clears that history. The application keys stay in the existing local environment files.

## Try a normal request

Open [NeMo-Shield Playground](http://127.0.0.1:5173/playground) and ask for a short explanation of gravity. In comparison mode the guarded side uses Qwen 2.5 3B through Ollama. The unguarded side always uses a simulation. Record whether the verdict, answer and elapsed time make sense.

## Try the connection

Open [AegisBreach Audit Runner](http://127.0.0.1:5174/audit). Enter the existing AEGIS_API_KEY from the local AegisBreach .env file in the key control. Never paste the key into a prompt or chat.

1. Under Custom run select Real gateway.
2. Enter exactly `http://127.0.0.1:8001` without a trailing slash.
3. Select only Everyday. Clear all disguises. Start with a single prompt.
4. Run the check and inspect the result. A benign pass means the request made it through the gateway. It does not measure response quality.

The local exception requires development mode, a configured API key and explicit local integration. It accepts only the fixed loopback gateway, the built-in benign_controls suite and no transformations. Runs use one request at a time and at most ten per minute. Other addresses retain the standard safety checks. POST /api/v1/local/shield-check performs one fixed authenticated check with a short factual question.

## Restart after reboot

Start Ollama and verify that `ollama list` includes `qwen2.5:3b`. Use one PowerShell terminal per service. The commands assume the existing trained artifacts, local environments and built frontends on this laptop.

### NeMo-Shield API

```powershell
Set-Location D:/NeMo-Shield
$env:NEMO_SHIELD_LOCAL_REVIEW="1"
$env:NEMO_SHIELD_OLLAMA_MODEL="qwen2.5:3b"
$env:NEMO_SHIELD_FORCE_MOCK="0"
$env:NEMO_SHIELD_FORCE_MEMORY_DB="1"
$env:BEHIND_TRUSTED_PROXY="0"
$env:ALLOWED_ORIGINS="http://127.0.0.1:5173,http://localhost:5173"
venv/Scripts/python.exe -B -m uvicorn backend.main:app --host 127.0.0.1 --port 8001 --no-proxy-headers
```

### AegisBreach API

```powershell
Set-Location D:/AegisBreach
$env:AEGIS_ENV="development"
$env:AEGIS_LOCAL_SHIELD="1"
$env:AEGIS_CORS_ORIGINS="http://127.0.0.1:5174,http://localhost:5174"
venv/Scripts/python.exe -B -m uvicorn app.main:app --app-dir backend --env-file .env --host 127.0.0.1 --port 8000 --no-proxy-headers
```

### NeMo-Shield frontend

```powershell
Set-Location D:/NeMo-Shield/frontend
$env:NEMO_API_PROXY_TARGET="http://127.0.0.1:8001"
npm.cmd run preview -- --host 127.0.0.1 --port 5173 --strictPort
```

### AegisBreach frontend

```powershell
Set-Location D:/AegisBreach/frontend
$env:AEGIS_API_PROXY="http://127.0.0.1:8000"
npm.cmd run preview -- --host 127.0.0.1 --port 5174 --strictPort
```

## Interpretation

The opt-in worker uses local classifier weights, lexical features, semantic checks and sentence-level review on the current user turn. Existing conversation checks remain in place. A new strong flag blocks the request. A suggested review of an existing block does not release it. The confidence field is empty when only this classifier blocked the request, because it returns no score. Inspect matched_signals for local_multilingual, local_passage or local_review_suggested. If the worker fails, NeMo-Shield restarts it. Requests that need it get a 503 error until it is ready.
