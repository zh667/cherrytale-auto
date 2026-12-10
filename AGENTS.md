# AGENTS.md

Guidance for human contributors and coding agents working in `cherrytale-auto`.

## Authoritative Docs

- Scope, lifecycle, and compatibility policy: [docs/PROJECT-PROFILE.md](docs/PROJECT-PROFILE.md)
- Module contracts, dependency rules, and state ownership: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- Game UI & campaign logic evidence: [docs/GAME-LOGIC-VERIFICATION.md](docs/GAME-LOGIC-VERIFICATION.md)

## Non-Negotiable Safety & Legal Guardrails

1. **Zero game assets in Git**: Never commit game screenshots, extracted textures, client binaries, localization dumps, or decompiled code (`local_captures/`, `logs/`, `*.png` are gitignored).
2. **No protocol spoofing / memory hacking / CAPTCHA bypass**: This project is strictly local UI vision + OCR + standard OS window input automation.
3. **Fail-closed diamond spending guard**: Never weaken or add a bypass switch for `DiamondSafetyGuard` in `src/cherrytale_auto/domain/safety.py`. Stamina depletion stops execution safely by default (never buys stamina with diamonds, never auto-consumes potions unless explicitly redesigned with user consent).

## Engineering Conventions

- Follow `project-standards` CORE principles:
  - Keep `domain/` 100% pure Python (zero imports from `win32*`, `cv2`, `rapidocr*`, `tkinter`, `PIL`). Enforced by `tests/test_architecture_bounds.py`.
  - Keep OS / file / GUI side effects confined to `adapters/` and `ui/`.
  - Verify public contracts with offline unit/integration tests before claiming completion.
  - Report actual executed checks and clearly distinguish offline test evidence from live desktop verification.
- Git commits: English Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`).

## Verification Commands

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

If `ruff` / `pytest` are installed:

```powershell
ruff check src tests
pytest -q
```
