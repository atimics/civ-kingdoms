# Civ Kingdoms — Claude Code Context

## What This Is

LLM-powered AI civilizations for Unciv. A custom multiplayer server that intercepts save files and lets Claude control nations with persistent memory and distinct personalities.

## Tech Stack

- **Python 3.10+** with FastAPI/uvicorn
- **OpenRouter API** (any OpenAI-compatible endpoint works)
- **JPype** (optional) for Java interop with Unciv.jar

## Architecture

```
main.py          → CLI entry point, wires everything together
server.py        → FastAPI app implementing Unciv's multiplayer protocol
controller.py    → Event-driven orchestrator, spawns AI policy sessions
ai_brain.py      → LLM prompt construction and API calls
memory.py        → Persistent per-civ relationship/strategy memory
events.py        → GameDiffer detects meaningful state changes
game_state.py    → Unciv save file parser
save_editor.py   → Applies LLM decisions back to save files
game_engine.py   → Optional Java bridge for full game logic
config.py        → Configuration and personality presets
dashboard.html   → Real-time web UI
```

## Key Design Decisions

- **Event-driven, not polling**: AI civs only think when something meaningful happens
- **Persistent memory**: Civs remember relationships across turns (./civ_memory/)
- **Tiered models**: Cheap models for routine, expensive for crises
- **Save file interception**: Zero Unciv code changes needed — works via multiplayer protocol

## Running

```bash
pip install -e .
export OPENROUTER_API_KEY=sk-or-...
python -m civ_kingdoms.main --port 8080
```

## Testing

No test suite yet. Manual testing via Unciv multiplayer.

## Conventions

- 4-space indentation (Python standard)
- Type hints throughout
- loguru for all logging
- Dataclasses for structured data
