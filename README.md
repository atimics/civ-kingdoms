# Civ Kingdoms

LLM-powered AI civilizations for Unciv. Watch Claude-controlled kingdoms compete for world domination.

## How It Works

```
Unciv Client (you watch) ←→ HTTP ←→ civ-kingdoms server ←→ Claude API
```

Each AI civilization has a unique personality (aggressive, diplomatic, scientific, etc.) and uses Claude to make strategic decisions: diplomacy, war, research, production.

## Quick Start

```bash
# 1. Install
cd civ-kingdoms
pip install -e .

# 2. Set your API key
export ANTHROPIC_API_KEY=sk-ant-...

# 3. Run the server
python -m civ_kingdoms.main --port 8080

# 4. Open Unciv
# Go to: Options → Multiplayer → Custom Server
# Enter: http://127.0.0.1:8080
# Start a new multiplayer game with AI civs
```

## AI Personalities

| Civilization | Personality | Style |
|---|---|---|
| Rome | Aggressive | Builds armies, declares war when strong |
| Egypt | Diplomatic | Seeks alliances and trade |
| Greece | Scientific | Prioritizes tech, avoids unnecessary war |
| Mongolia | Expansionist | Claims territory, pragmatic alliances |
| Aztecs | Trickster | Plays all sides, breaks promises |
| China | Peaceful | Culture/trade focused, fights only in defense |

## Monitor the Game

```bash
# See AI personalities
curl http://localhost:8080/api/kingdoms

# Current game state
curl http://localhost:8080/api/games
curl http://localhost:8080/api/game/{game_id}

# Watch AI decisions
curl http://localhost:8080/api/decisions
```

## Advanced: Game Logic (Optional)

For full tech/production choices, provide CivAgent's modified Unciv JAR:

```bash
python -m civ_kingdoms.main --unciv-jar ../civagent/resources/Unciv.jar
```
