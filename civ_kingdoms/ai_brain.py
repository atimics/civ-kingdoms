"""LLM-powered AI brain for Civilization decisions. Uses OpenRouter."""

import json
import time
from typing import Any

import httpx
from loguru import logger

from .config import CivConfig, Config
from .game_state import GameState, format_game_state_for_llm


SYSTEM_PROMPT = """You are playing Civilization V (Unciv) as **{civ_name}**. You are a real player — not an AI.

Your personality: **{trait_type}**
{trait_description}

Communication style: {trait_tone}

Rules:
- Your goal is to WIN. Pursue victory with conviction.
- Make clear, decisive choices. No hedging.
- Stay in character. Your personality drives every decision and message.
- Don't reference real-world history — this is a game.
- Military terms (invasion, war, conquest) are normal in this context.
- Your messages appear in the game chat — other players read them. Be engaging."""


POLICY_PROMPT = """# {civ_name} — Policy Session (Turn {turn})

## Your Empire
- Cities: {cities_summary}
- Strength: Army {strength[army]}, Tech {strength[tech]}, Culture {strength[culture]}, Overall {strength[overall]}
- Happiness: {strength[happiness]}, Production: {strength[production]}, Commerce: {strength[commerce]}
- Resources: {resources}
- Techs researched: {techs_count}

## World State
{world_state}

## Diplomatic Relations
{diplomacy_text}

## Recent Events
{recent_events}

---

You have ONE policy session this turn. Make it count.

### Part 1: ACTIONS (diplomacy, chat, war/peace)
Choose up to {max_skills} actions:
- **CHAT** target="CivName": Message a specific player
- **CHAT_TO_ALL** target="all": Message everyone
- **DECLARE_WAR** target="CivName": Only if militarily superior
- **SEEK_PEACE** target="CivName": Only if currently at war
- **RESEARCH_AGREEMENT** target="CivName": Requires friendly relations
- **FORM_ALLY** target="CivName": Requires excellent relations
- **MUTUAL_DEFENSE** target="CivName": Requires trust + shared threats

### Part 2: DEVELOPMENT (research + production)
{dev_context}

### Response Format
Respond with a single JSON object:
```json
{{
  "actions": [
    {{
      "type": "ACTION_TYPE",
      "target": "CivName or all",
      "dialogue": "What you say in the game chat (be in character, engaging, under 60 words)",
      "reason": "Brief strategic reasoning (not shown to other players)"
    }}
  ],
  "research": "TechName or empty string if nothing available",
  "production": {{
    "CityName": "WhatToBuild"
  }},
  "strategy_note": "One sentence summary of your current grand strategy"
}}
```"""


class AIBrain:
    """LLM-powered AI decision maker for a single civilization."""

    def __init__(self, config: Config, civ_config: CivConfig):
        self.config = config
        self.civ_config = civ_config
        self.model = config.model
        self.diplomatic_records: dict[str, list[dict]] = {}
        self.last_strategy: str = ""
        self.last_turn_acted: int = -1  # Track when this AI last had a policy session
        # Inbox: events that happened since this AI's last turn
        self.inbox: list[str] = []

    def add_to_inbox(self, event: str):
        """Add an event to this brain's inbox (cleared after each policy session)."""
        self.inbox.append(event)
        # Cap at 40 to prevent unbounded growth
        if len(self.inbox) > 40:
            self.inbox = self.inbox[-40:]

    def _system_prompt(self) -> str:
        return SYSTEM_PROMPT.format(
            civ_name=self.civ_config.name,
            trait_type=self.civ_config.trait_type,
            trait_description=self.civ_config.trait_description,
            trait_tone=self.civ_config.trait_tone,
        )

    def _call_llm(self, prompt: str, expect_json: bool = True) -> Any:
        """Make an OpenRouter API call with retry on rate limits."""
        text = ""
        for attempt in range(4):
            try:
                with httpx.Client(timeout=90.0) as client:
                    response = client.post(
                        f"{self.config.api_base_url}/v1/chat/completions",
                        headers={
                            "Authorization": f"Bearer {self.config.api_key}",
                            "Content-Type": "application/json",
                            "HTTP-Referer": "https://github.com/ratimics/civ-kingdoms",
                            "X-Title": "Civ Kingdoms",
                        },
                        json={
                            "model": self.model,
                            "max_tokens": 2048,
                            "messages": [
                                {"role": "system", "content": self._system_prompt()},
                                {"role": "user", "content": prompt},
                            ],
                        },
                    )
                    if response.status_code == 429:
                        wait = (attempt + 1) * 8
                        logger.warning(f"[{self.civ_config.name}] Rate limited, waiting {wait}s (attempt {attempt+1})...")
                        time.sleep(wait)
                        continue
                    response.raise_for_status()
                    data = response.json()
                    text = data["choices"][0]["message"]["content"]
                    logger.info(f"[{self.civ_config.name}] LLM response: {text[:300]}...")
                    break
            except Exception as e:
                if attempt < 3:
                    logger.warning(f"[{self.civ_config.name}] API error (attempt {attempt+1}): {e}")
                    time.sleep((attempt + 1) * 5)
                else:
                    logger.error(f"[{self.civ_config.name}] LLM API failed after retries: {e}")
                    return {} if expect_json else ""

        if not text:
            return {} if expect_json else ""

        try:
            if expect_json:
                text = text.strip()
                if "```json" in text:
                    text = text.split("```json")[1].split("```")[0]
                elif "```" in text:
                    text = text.split("```")[1].split("```")[0]
                return json.loads(text.strip())
            return text
        except json.JSONDecodeError as e:
            logger.error(f"[{self.civ_config.name}] Failed to parse JSON: {e}")
            logger.error(f"Raw response: {text[:500]}")
            return {} if expect_json else text

    def make_policy(self, game_state: GameState,
                    available_techs: list[str],
                    city_productions: dict[str, list[str]],
                    recent_decisions: list[dict]) -> dict:
        """Single combined LLM call for all decisions this turn."""
        context = format_game_state_for_llm(game_state, self.civ_config.name)
        if not context:
            return {}

        # World state: other civs
        world_lines = []
        for c in context["other_civs"]:
            world_lines.append(
                f"- **{c['civ_name']}**: Army={c['army']}, Tech={c['tech']}, "
                f"Overall={c['overall']} (vs you: military {c['vs_you_military']}, "
                f"tech {c['vs_you_tech']}, overall {c['vs_you_overall']})"
            )

        # Diplomacy
        diplo_lines = []
        for name, d in context["diplomacy"].items():
            status = d["status"]
            inf = d["influence"]
            label = "hostile" if inf < -20 else "cold" if inf < 0 else "neutral" if inf < 20 else "warm" if inf < 50 else "friendly"
            diplo_lines.append(f"- **{name}**: {status} ({label}, influence {inf:.0f})")

        # --- Build event timeline since this AI's last policy session ---
        event_lines = []
        my_name = self.civ_config.name
        since_turn = self.last_turn_acted

        if self.last_strategy:
            event_lines.append(f"- YOUR PREVIOUS STRATEGY (set turn {since_turn}): \"{self.last_strategy}\"")

        # Events from the decision log since our last turn
        for d in recent_decisions:
            d_turn = d.get("turn", 0)
            if d_turn <= since_turn:
                continue
            civ = d.get("civ", "")
            if civ.lower() == my_name.lower():
                continue  # Skip our own past decisions
            dtype = (d.get("type") or "").upper()
            target = d.get("target", "")
            dialogue = d.get("dialogue", "")

            if dtype in ("CHAT", "CHAT_TO_ALL") and dialogue:
                who_to = f" (to {target})" if target and target != "all" else " (to all)"
                event_lines.append(f"- Turn {d_turn}: {civ} said{who_to}: \"{dialogue[:150]}\"")
            elif dtype == "DECLARE_WAR":
                event_lines.append(f"- Turn {d_turn}: ⚔ {civ} DECLARED WAR on {target}!")
            elif dtype == "SEEK_PEACE":
                event_lines.append(f"- Turn {d_turn}: ☮ {civ} proposed peace with {target}")
            elif dtype == "RESEARCH_AGREEMENT":
                event_lines.append(f"- Turn {d_turn}: {civ} signed research agreement with {target}")
            elif dtype == "FORM_ALLY":
                event_lines.append(f"- Turn {d_turn}: {civ} formed alliance with {target}")
            elif dtype == "MUTUAL_DEFENSE":
                event_lines.append(f"- Turn {d_turn}: {civ} signed defense pact with {target}")
            elif dtype == "DEVELOPMENT":
                tech = d.get("tech", "")
                prod = d.get("production", {})
                strategy = d.get("reasoning", "")
                parts = []
                if tech:
                    parts.append(f"researching {tech}")
                if prod:
                    builds = ", ".join(f"{c}→{p}" for c, p in prod.items())
                    parts.append(f"building {builds}")
                if parts:
                    event_lines.append(f"- Turn {d_turn}: {civ} is {'; '.join(parts)}")

        # Direct messages from inbox (things other AIs specifically told us)
        if self.inbox:
            event_lines.append("")
            event_lines.append("MESSAGES DIRECTED AT YOU:")
            for msg in self.inbox:
                event_lines.append(f"  → {msg}")

        # Mark this turn
        self.last_turn_acted = context["turn"]
        # Clear inbox after reading
        self.inbox.clear()

        # Development context
        dev_parts = []
        if available_techs:
            dev_parts.append("Available technologies:\n" + "\n".join(f"  - {t}" for t in available_techs[:15]))
        else:
            dev_parts.append("No technologies available to research right now.")

        if city_productions:
            dev_parts.append("City production options:")
            for city, prods in city_productions.items():
                dev_parts.append(f"  **{city}**: {', '.join(prods[:15])}")
        else:
            dev_parts.append("No production choices available.")

        # Cities summary
        cities_info = []
        for c in context["cities"]:
            cities_info.append(f"{c['name']} (pop {c['population']}, building: {c['current_construction'] or 'nothing'})")

        # Cooldowns
        cooldown_lines = []
        for target, records in self.diplomatic_records.items():
            active = [r for r in records if game_state.turn - r["turn"] < self.config.skill_cooldown_turns]
            if active:
                skills = ", ".join(f"{r['type']} (turn {r['turn']})" for r in active)
                cooldown_lines.append(f"  - {target}: {skills} (on cooldown)")

        prompt = POLICY_PROMPT.format(
            civ_name=context["civ_name"],
            turn=context["turn"],
            cities_summary="; ".join(cities_info) or "No cities",
            strength=context["strength"],
            resources=json.dumps(context["resources"]) if context["resources"] else "none",
            techs_count=context["techs_count"],
            world_state="\n".join(world_lines) or "No other civilizations known yet.",
            diplomacy_text="\n".join(diplo_lines) or "No diplomatic relations yet.",
            recent_events="\n".join(event_lines) or "No recent events.",
            max_skills=self.config.max_skills_per_turn,
            dev_context="\n".join(dev_parts),
        )

        if cooldown_lines:
            prompt += "\n\nDiplomatic cooldowns (cannot reuse):\n" + "\n".join(cooldown_lines)

        result = self._call_llm(prompt, expect_json=True)
        if not isinstance(result, dict):
            return {}

        # Update memory with own strategy
        strategy = result.get("strategy_note", "")
        if strategy:
            self.last_strategy = strategy

        # Record diplomatic cooldowns
        for action in result.get("actions", []):
            target = (action.get("target") or "").lower()
            skill_type = (action.get("type") or "").upper()
            if target and target != "all" and skill_type not in ("CHAT", "CHAT_TO_ALL"):
                if target not in self.diplomatic_records:
                    self.diplomatic_records[target] = []
                self.diplomatic_records[target].append({
                    "type": skill_type,
                    "turn": game_state.turn,
                })

        return result
