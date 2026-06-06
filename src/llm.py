"""Minimal Ollama wrapper for the agent experiment.

Single chokepoint for all LLM calls so temp=0 and model choice stay controlled
(the experiment's invariant: both agents share one model, one temperature).
"""
from __future__ import annotations
import ollama

DEFAULT_MODEL = "qwen3.5:4b"  # Phase 0 gate decides if this holds; escalate to qwen3:8b / qwen3.5:9b if shaky


def chat(messages, *, model: str = DEFAULT_MODEL, tools=None, fmt=None,
         think: bool = False, temperature: float = 0.0, num_predict: int = 4096):
    """One controlled chat call.

    - temperature pinned to 0 by default (the controlled variable).
    - tools: OpenAI-style tool schemas (enables function calling).
    - fmt: a JSON schema dict -> forces structured output.
    - think: qwen3 reasoning trace; off by default for clean/fast structured output.
    - num_predict: hard cap on generated tokens — a backstop against think-mode runaways.
    """
    kwargs = {
        "model": model,
        "messages": messages,
        "options": {"temperature": temperature, "num_predict": num_predict},
    }
    if tools:
        kwargs["tools"] = tools
    if fmt is not None:
        kwargs["format"] = fmt
    try:
        return ollama.chat(think=think, **kwargs)
    except TypeError:
        # older ollama-py without `think`
        return ollama.chat(**kwargs)
