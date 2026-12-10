# NorthStar Studio · Codex entry

Read `CLAUDE.md` for the shared project rules. The only skill bodies live in `.claude/skills/*/SKILL.md`; read the matching source when invoked, do not create duplicate copies for Codex.

For repository development, skip creator onboarding/welcome and use synthetic data. Never commit real profiles, cookies, content records or analytics. Validate changes with:

```bash
python3 -m unittest discover -s tests -v
python3 engine/test_judge.py
python3 engine/test_baseline.py
python3 scripts/demo.py
```

For creator work: choose the profile directory, use `docs/content-ledger.md` to connect a selected topic to publication and review. Draft copy stays in conversation; confirmed copy alone goes into the creator's files. Missing metrics remain unknown. Separate observations from causal hypotheses. Playbook changes require the creator's confirmation.
