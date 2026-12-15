"""Bilingual labels and model presentation for the design-locked Qt screens."""

from model_client import MODELS

PROVIDERS = {
    "opencode": "OpenCode Go", "gemini": "Google Gemini", "openai": "OpenAI",
    "anthropic": "Anthropic", "deepseek": "DeepSeek",
}
MODEL_NAMES = {
    "gpt-6-luna": "GPT-6 Luna", "deepseek-v4.1-flash": "DeepSeek V4.1 Flash",
    "glm-5.3-flash": "GLM 5.3 Flash", "gemini-3.1-flash-lite": "Gemini 3.1 Flash-Lite",
    "gemini-3.5-flash-lite": "Gemini 3.5 Flash-Lite", "gemini-3.8-flash": "Gemini 3.8 Flash",
    "gpt-5.4-mini": "GPT-5.4 mini", "gpt-5.4": "GPT-5.4",
    "claude-haiku-5-5": "Claude Haiku 5.5", "claude-sonnet-5-5": "Claude Sonnet 5.5",
}
SCENARIO_CARDS = {
    "development": "code", "everyday": "chat", "learning": "book", "writing": "edit", "work": "case",
}


def scenario_labels(labels, key):
    return SCENARIO_CARDS[key], labels("scene_" + key), labels("scene_note_" + key)


def model_name(identity):
    model = MODELS.get(identity)
    return MODEL_NAMES.get(model.model_id, model.model_id) if model else identity
