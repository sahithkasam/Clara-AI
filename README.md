# Clara Agent Pipeline (Zero-Cost, Local)

Convert demo + onboarding call transcripts into structured JSON configuration files for a Retell AI voice agent.

## Architecture

Two pipelines run locally:

### Pipeline A: Demo → v1
Input: transcript file in `data/demo_calls/`

Steps:
1. Load transcript
2. Extract structured account info → `memo.json`
3. Generate agent draft spec → `agent_spec.json`
4. Write to `outputs/accounts/<account_id>/v1/`

### Pipeline B: Onboarding → v2
Input: transcript file in `data/onboarding_calls/`

Steps:
1. Load existing `outputs/accounts/<account_id>/v1/memo.json`
2. Extract updates from onboarding transcript
3. Update memo conservatively (only overwrite fields explicitly provided)
4. Regenerate agent spec
5. Produce `changelog.md` diff between v1 and v2
6. Write to `outputs/accounts/<account_id>/v2/`

## Extraction logic (zero-cost)

Default: rule-based extraction (regex/keyword matching). It **never invents values**.

Optional (preferred): local Ollama extraction.
- Uses `OLLAMA_MODEL` to enable, and `OLLAMA_BASE_URL` (default `http://localhost:11434`).
- Still enforces: **no hallucinations**; missing fields must remain null/empty and be listed in `questions_or_unknowns`.

## Project structure

- `scripts/`
  - `extract_account_memo.py`
  - `generate_agent_spec.py`
  - `update_agent_from_onboarding.py`
  - `diff_versions.py`
- `data/demo_calls/` (place demo transcripts here)
- `data/onboarding_calls/` (place onboarding transcripts here)
- `outputs/accounts/<account_id>/v1/` (generated)
- `outputs/accounts/<account_id>/v2/` (generated)
- `workflows/n8n_workflow.json` (optional n8n workflow)

## How to run locally

From the repo root:

### Rule-based only (no Ollama)

```bash
python3 run_pipeline.py --no-ollama
```

### With Ollama (optional)

```bash
export OLLAMA_MODEL="llama3.1:8b"
# export OLLAMA_BASE_URL="http://localhost:11434"  # optional
python3 run_pipeline.py
```

## Transcript naming

For best results, include the account id in the filename:

- `data/demo_calls/account_<account_id>_demo.txt`
- `data/onboarding_calls/account_<account_id>_onboarding.txt`

The extractor also supports `Account ID: ...` inside the transcript.

For onboarding, you may provide either an onboarding transcript (`.txt`/`.md`) or a structured onboarding form (`.json`).
If both exist for the same account, the pipeline prefers the `.json` form.

## Outputs

The runner writes:
- `outputs/accounts/<account_id>/v1/memo.json`
- `outputs/accounts/<account_id>/v1/agent_spec.json`
- `outputs/accounts/<account_id>/v2/memo.json`
- `outputs/accounts/<account_id>/v2/agent_spec.json`
- `outputs/accounts/<account_id>/v2/changelog.md`
- `outputs/accounts/<account_id>/v2/conflicts.json` (only if onboarding input contradicts existing v1 values)
- `outputs/batch_report.json` (simple batch metrics)
- `outputs/task_tracker.json` (mock tracking items, zero-cost)

## n8n (local, Docker)

This repo includes a minimal Docker Compose file for running n8n locally.

### Start n8n

```bash
docker compose up
```

Open `http://localhost:5678`.

### Import the workflow

1. In n8n, go to **Workflows** → **Import from File**
2. Import [workflows/n8n_workflow.json](clara-agent-pipeline/workflows/n8n_workflow.json)
3. Update the Execute Command node working directory if needed, so it runs from the repo root.

### Environment variables

- `OLLAMA_MODEL` (optional) enables local Ollama extraction
- `OLLAMA_BASE_URL` (optional, default `http://localhost:11434`)
- `TZ` / `GENERIC_TIMEZONE` (optional, used by n8n container)

## Retell setup (manual import)

If Retell agent creation via API is not available on free tier, use the generated `agent_spec.json` as your draft configuration:

1. Create/choose an agent in Retell UI
2. Copy the `system_prompt` from `outputs/accounts/<account_id>/<version>/agent_spec.json`
3. Apply basic settings like voice style and transfer/fallback logic based on the same JSON

## Batch run (all dataset files)

Place all files in the `data/` folders, then run:

```bash
python3 run_pipeline.py --no-ollama
```

Re-running is safe: existing `v1/` and `v2/` outputs are not overwritten.

## Limitations

- Rule-based extraction depends on transcript formatting; use labeled sections like `Business Hours: ...` when possible.
- List diffs are index-based (simple, deterministic), not semantic set matching.
- This generates a "draft" agent spec; you may want to review the `system_prompt` and routing text.
- Audio recordings are not ingested directly here. If test inputs are audio, they must be transcribed upstream into `.txt`/`.md` transcripts, then placed into the `data/` folders.
