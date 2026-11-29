# Flagsmith Hackathon Demo & Submission Runbook (SHIP-365)

This runbook covers the live demo flow, reproduction commands, judge Q&A, and submission checklist for Metis + Flagsmith.

## 1. Storyline (2–3 min video)

1. **Problem:** Metis orchestrates 5+ external dependencies (OpenAI-compatible LLMs, Exa, Sarvam, Linear, Notion) with no runtime control or safe experimentation.
2. **Solution:** Async `FeatureFlagProvider` port (`StaticProvider` for CI/offline, `FlagsmithProvider` for live local evaluation with a `ser.` server-side key), per-provider & integration kill switches, JSON remote config (`model_routing`, `rate_limits`, `capabilities`, `run_budget_usd`, `max_steps`), and the `model_routing_strategy` multivariate experiment.
3. **Live Kill Switch Demo:**
   - Start with `FEATURE_FLAG_PROVIDER=flagsmith` and `FLAGSMITH_ENVIRONMENT_KEY=ser.<key>` in `.env`.
   - In the Metis UI (`http://localhost:3000`), show an active workspace (e.g. NVIDIA NIM via the OpenAI-compatible Language Model form) completing an interview step.
   - Toggle `llm_enabled` **off** in Flagsmith Cloud → LLM calls fail immediately with `ProviderNotConfiguredError` (`reason: kill_switch`) and `simulate_experiment.py` reports `120 / 120` blocked.
   - Toggle `llm_enabled` **back on** → runs succeed immediately after environment refresh.
4. **Live Multivariate Experiment Demo:**
   - Run the simulated traffic script across all 3 variations (`cost_optimized`, `quality_optimized`, `balanced`):

     ```bash
     # Host (uv)
     cd server
     uv run --env-file ../.env python scripts/simulate_experiment.py --provider flagsmith --runs 120

     # Or inside the running Docker api container (scripts/ is not baked into the image)
     docker compose exec -T api python - --provider flagsmith --runs 120 < server/scripts/simulate_experiment.py
     ```

   - Observed live Flagsmith Cloud run (120 runs, `llm_enabled` ON): `cost_optimized` 35 exposures / 26 conversions (74.3%), `quality_optimized` 39 / 26 (66.7%), `balanced` 46 / 39 (84.8%); with `llm_enabled` OFF: 120 / 120 blocked.
   - Note: `FlagsmithProvider.track_event` logs `feature_flags.event_tracked` locally because the Flagsmith Python server SDK does not expose a custom conversion event API; if your Flagsmith warehouse connection requires ingested conversion events, seed `run_completed_successfully` via your Flagsmith analytics/warehouse pipeline before refreshing results.
   - Open the Flagsmith dashboard to show live feature evaluations / Bayesian win probability (>90% for the winning variation when warehouse events are connected).
5. **Agent Skill Workflow:**
   - Walk through [`.agents/skills/flagsmith-manage-experiment.md`](../.agents/skills/flagsmith-manage-experiment.md) running the `flagsmith` CLI workflow (`flagsmith flag list`, experiment creation/monitoring, and human-gated rollout/cleanup).

## 2. Judge Q&A Notes

- **Why is there only one "Language Model" form in the UI instead of separate OpenAI / Anthropic / Google options?**
  Metis uses a single OpenAI-compatible BYOK gateway (`Base URL` + `Model` + `API key`), so any workspace can connect OpenAI, NVIDIA NIM, or a local endpoint. `LLMGateway` inspects the `base_url` host and automatically enforces the matching Flagsmith kill switch (`llm_openai_enabled`, `llm_anthropic_enabled`, `llm_google_enabled`, `llm_local_enabled`).
- **Why do the Flagsmith JSONs list `gpt-4o-mini` / `gpt-4o` while the portal uses NVIDIA?**
  The `interviewer`/`researcher`/`scorer`/`planner` JSONs are used by `simulate_experiment.py` to model OpenAI cost-vs-quality tiers. In the live `LLMGateway`, routing checks `tier`, `default`, or `fallback` and safely falls back to the workspace's saved model (e.g. NVIDIA NIM) if no override key matches—so experiments never break a workspace's active provider. Adding `"default": "<model-id>"` in Flagsmith overrides the live model remotely.

## 3. CI / Offline Reproduction

```bash
cd server
uv run python scripts/simulate_experiment.py --provider static --runs 120
uv run pytest tests/scripts/test_simulate_experiment.py tests/adapters/feature_flags/ -k "not cloud"
```

## 4. Submission Checklist

- [x] Simulated traffic script (`server/scripts/simulate_experiment.py`) running 100+ planning runs across all 3 variations (`StaticProvider` for CI, `FlagsmithProvider` for live demo)
- [x] `README.md` updated with Flagsmith setup, kill switches, JSON remote config, and experiment reproduction
- [x] `.env.example` updated with all `FF_*` environment variables documented
- [x] Live `FlagsmithProvider` run verified against Flagsmith Cloud (`llm_enabled` ON/OFF + 120-run traffic split); Bayesian dashboard (>90%) requires Flagsmith warehouse conversion ingestion
- [ ] Demo video (2–3 min voiceover + screen recording)
- [ ] Public GitHub repo URL + hackathon submission form
- [ ] Star Flagsmith on GitHub
