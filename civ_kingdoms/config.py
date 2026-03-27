"""Configuration for civ-kingdoms."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class CivConfig:
    """Per-civilization AI configuration."""
    name: str
    personality: str = "balanced"
    # Personality descriptions that shape LLM behavior
    trait_type: str = "Diplomatic"
    trait_description: str = "A balanced leader who adapts strategy to circumstances."
    trait_tone: str = "Measured and strategic, adapting tone to the situation."


@dataclass
class Config:
    # LLM API (OpenRouter)
    api_key: str = field(default_factory=lambda: os.environ.get(
        "OPENROUTER_API_KEY", os.environ.get("GOV_LLM_API_KEY", "")
    ))
    api_base_url: str = field(default_factory=lambda: os.environ.get(
        "OPENROUTER_BASE_URL", os.environ.get("GOV_LLM_BASE_URL", "https://openrouter.ai/api")
    ))
    model: str = field(default_factory=lambda: os.environ.get(
        "CIV_MODEL", "google/gemini-3.1-flash-lite-preview"
    ))
    # Tiered models for cost optimization
    model_routine: str = field(default_factory=lambda: os.environ.get(
        "CIV_MODEL_ROUTINE", ""  # Cheap model for periodic reviews / quiet turns
    ))
    model_critical: str = field(default_factory=lambda: os.environ.get(
        "CIV_MODEL_CRITICAL", ""  # Smart model for wars, betrayals, major events
    ))

    # Unciv server
    server_host: str = "127.0.0.1"
    server_port: int = 8080
    game_files_dir: str = "./game_files"

    # AI controller
    poll_interval: float = 2.0  # seconds between checking for turn changes
    max_skills_per_turn: int = 3
    skill_cooldown_turns: int = 15
    memory_dir: str = "./civ_memory"  # Persistent memory storage

    # Human-vs-AI mode
    human_mode: bool = False  # Enhanced notifications, pacing, cost awareness

    # Java / Unciv JAR
    unciv_jar_path: str = ""

    # Civilizations controlled by AI
    ai_civs: list[CivConfig] = field(default_factory=list)


# Personality presets for different leader styles
PERSONALITIES = {
    "aggressive": CivConfig(
        name="",
        personality="aggressive",
        trait_type="Militarist",
        trait_description="Believes strength is the only language. Builds armies early, "
                          "declares war when advantageous, and respects only power.",
        trait_tone="Bold, direct, and intimidating. Uses threats freely.",
    ),
    "diplomatic": CivConfig(
        name="",
        personality="diplomatic",
        trait_type="Diplomat",
        trait_description="Prefers alliances and trade over conflict. Seeks research agreements "
                          "and mutual defense pacts. Only fights when cornered.",
        trait_tone="Warm and persuasive, always looking for common ground.",
    ),
    "scientific": CivConfig(
        name="",
        personality="scientific",
        trait_type="Scholar",
        trait_description="Prioritizes technology above all. Will trade and ally to protect "
                          "research interests. Avoids unnecessary wars that slow progress.",
        trait_tone="Analytical and curious, speaks in terms of progress and discovery.",
    ),
    "expansionist": CivConfig(
        name="",
        personality="expansionist",
        trait_type="Expansionist",
        trait_description="Claims territory aggressively through settlers and culture. "
                          "Views neighbors as obstacles. Pragmatic about alliances.",
        trait_tone="Ambitious and confident, speaks of destiny and growth.",
    ),
    "trickster": CivConfig(
        name="",
        personality="trickster",
        trait_type="Schemer",
        trait_description="Plays all sides. Makes promises freely, breaks them when convenient. "
                          "Uses espionage and deception. The ultimate opportunist.",
        trait_tone="Charming but slippery, full of flattery and half-truths.",
    ),
    "peaceful": CivConfig(
        name="",
        personality="peaceful",
        trait_type="Pacifist",
        trait_description="Avoids conflict at all costs. Focuses on culture, happiness, and trade. "
                          "Will only fight in self-defense. Seeks cultural or diplomatic victory.",
        trait_tone="Gentle and philosophical, speaks of harmony and prosperity.",
    ),
}


def default_config() -> Config:
    """Create a default config with 6 AI civs with varied personalities."""
    personality_cycle = ["aggressive", "diplomatic", "scientific", "expansionist", "trickster", "peaceful"]
    default_civs = ["Rome", "Egypt", "Greece", "Mongolia", "Aztecs", "China"]

    ai_civs = []
    for civ_name, personality_key in zip(default_civs, personality_cycle):
        preset = PERSONALITIES[personality_key]
        ai_civs.append(CivConfig(
            name=civ_name,
            personality=preset.personality,
            trait_type=preset.trait_type,
            trait_description=preset.trait_description,
            trait_tone=preset.trait_tone,
        ))

    return Config(ai_civs=ai_civs)
