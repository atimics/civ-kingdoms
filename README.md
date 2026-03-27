# Civ Kingdoms

LLM-powered AI civilizations for [Unciv](https://github.com/yairm210/Unciv). Claude-controlled nations with distinct personalities compete for world domination — with persistent memory, grudges, and evolving strategies.

## Architecture

```
┌─────────────┐     HTTP PUT      ┌──────────────────┐     OpenRouter    ┌───────────┐
│  Unciv App  │ ──────────────→   │  civ-kingdoms    │ ──────────────→   │  Claude   │
│  (you play) │ ←────────────     │  server          │ ←────────────     │  API      │
└─────────────┘     HTTP GET      │                  │     JSON          └───────────┘
                                  │  ┌────────────┐  │
                                  │  │ Controller │  │
                                  │  │  ↓ events  │  │
                                  │  │ AI Brains  │  │
                                  │  │  ↓ memory  │  │
                                  │  │ Save Editor│  │
                                  │  └────────────┘  │
                                  └──────────────────┘
```

1. Unciv uploads save files after each turn via its multiplayer protocol
2. Controller parses the save, detects events (war, new cities, power shifts)
3. Event-driven: only affected civs run LLM policy sessions
4. AI decisions (diplomacy, research, production, chat) are applied to the save
5. Unciv downloads the modified save and continues

## Features

- **6 AI Personalities**: Aggressive, Diplomatic, Scientific, Expansionist, Trickster, Peaceful
- **Persistent Memory**: Each civ maintains a journal of relationships, betrayals, and strategic history across turns. They hold grudges and honor alliances.
- **Tiered Models**: Use cheap models for routine turns, expensive models for wars and crises. Skip LLM calls entirely when nothing meaningful changed.
- **Event-Driven**: AI civs only think when something happens — no wasted API calls on quiet turns.
- **In-Game Chat**: AIs trash-talk, negotiate, and threaten via WebSocket chat visible in Unciv.
- **War Room Dashboard**: Real-time web UI showing all AI decisions, diplomacy, and game state.
- **Human vs AI Mode**: Enhanced notifications showing AI personality and intentions when playing against them.

## Quick Start

```bash
# Install
cd civ-kingdoms
pip install -e .

# Set your API key (OpenRouter or any OpenAI-compatible API)
export OPENROUTER_API_KEY=sk-or-...
# Or: export GOV_LLM_API_KEY=...

# Run the server
python -m civ_kingdoms.main --port 8080

# Open Unciv → Options → Multiplayer → Custom Server
# Enter: http://127.0.0.1:8080
# Start a new multiplayer game with AI civs
```

## Playing Against AI

```bash
# Human mode: enhanced notifications + threat assessment endpoint
python -m civ_kingdoms.main --human-mode

# Check what the AIs think of you
curl http://localhost:8080/api/threat-assessment
```

## Cost Optimization

```bash
# Use tiered models to control costs
python -m civ_kingdoms.main \
  --model anthropic/claude-sonnet-4 \
  --model-routine google/gemini-2.0-flash \
  --model-critical anthropic/claude-opus-4
```

- **Routine** (periodic reviews, quiet turns): cheapest model
- **Default** (normal events): mid-tier model
- **Critical** (wars, betrayals, crises): best model
- State hashing skips LLM calls when nothing meaningful changed

## AI Personalities

| Civilization | Personality | Style |
|---|---|---|
| Rome | Aggressive | Builds armies, declares war when strong |
| Egypt | Diplomatic | Seeks alliances and trade |
| Greece | Scientific | Prioritizes tech, avoids unnecessary war |
| Mongolia | Expansionist | Claims territory, pragmatic alliances |
| Aztecs | Trickster | Plays all sides, breaks promises |
| China | Peaceful | Culture/trade focused, fights only in defense |

## Memory System

Each AI civ maintains persistent memory that survives across turns:

- **Relationship tracking**: Trust scores, betrayal counts, war records
- **Strategic journal**: Key decisions and outcomes
- **City history**: Cities gained and lost over time
- **Peak strength**: Self-assessment of growth trajectory

Memory is injected into the LLM prompt so civs can:
- Remember being backstabbed and refuse future treaties
- Honor long-standing alliances
- Adapt strategy based on past failures

Memory persists to disk in `./civ_memory/` as JSON files.

## Monitor the Game

```bash
# Dashboard
open http://localhost:8080/dashboard

# API endpoints
curl http://localhost:8080/api/kingdoms     # AI personalities
curl http://localhost:8080/api/games        # Active games
curl http://localhost:8080/api/game/{id}    # Game state
curl http://localhost:8080/api/decisions    # Recent AI decisions
curl http://localhost:8080/api/events       # Event timeline
```

## Advanced: Game Logic (Optional)

For full tech/production choices, provide CivAgent's modified Unciv JAR:

```bash
python -m civ_kingdoms.main --unciv-jar ../civagent/resources/Unciv.jar
```

## Actions

The LLM can choose from these actions each turn:

| Action | Effect |
|---|---|
| CHAT / CHAT_TO_ALL | Send in-game messages |
| DECLARE_WAR | Start war with another civ |
| SEEK_PEACE | Propose peace (must be at war) |
| RESEARCH_AGREEMENT | Sign research pact |
| FORM_ALLY | Full alliance (borders + research + defense) |
| MUTUAL_DEFENSE | Defensive pact |
| PRIORITIZE_UNIT | Rush-build a specific unit type |

Plus research and production choices for each city.

## Configuration

| Env Variable | Default | Description |
|---|---|---|
| `OPENROUTER_API_KEY` | — | API key for OpenRouter |
| `GOV_LLM_API_KEY` | — | Alternative API key env var |
| `CIV_MODEL` | `google/gemini-3.1-flash-lite-preview` | Default LLM model |
| `CIV_MODEL_ROUTINE` | — | Cheap model for quiet turns |
| `CIV_MODEL_CRITICAL` | — | Smart model for crises |

## Part of the RATiMICS Ecosystem

Civ Kingdoms demonstrates autonomous AI agents with distinct personalities competing in a shared world — a microcosm of the [RATiMICS](https://github.com/atimics) agent network.
