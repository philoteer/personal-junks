#!/usr/bin/env python3
import argparse
import json
import os
import sys
from typing import Optional, Tuple

import requests

# API Configuration
# Guide: https://github.com/posicube-services/postech/blob/main/README.md
# All providers use this endpoint. Authentication is x-api-key, not Bearer.
API_URL_OPENAI_COMPATIBLE = (
    "https://genai.postech.ac.kr/agent/openai_compatible/a1/v1/chat/completions"
)

# Model IDs published by the OpenAI Compatible API guide, not /models discovery.
# Reasoning models can be called directly even when Cline does not support them.
OPENAI_MODELS = (
    "gpt-6.1-sol",
    "gpt-6-astra",
    "gpt-6-luna",
    "gpt-5.6-terra",
)
GEMINI_MODELS = (
    "gemini-3.8-flash",
    "gemini-3.1-pro-preview",
)
CLAUDE_MODELS = (
    "claude-sonnet-5-5",
    "claude-opus-5-5",
    "claude-haiku-5-5",
)
DEFAULT_MODELS = {
    "openai": "gpt-5.6-terra",
    "gemini": GEMINI_MODELS[0],
    "claude": CLAUDE_MODELS[0],
}


def parse_provider(value: str) -> str:
    """Accept the provider names used by the CLI and API documentation."""
    normalized = value.strip().lower()
    if normalized in {"openai", "gpt"}:
        return "openai"
    if normalized in {"gemini", "google"}:
        return "gemini"
    if normalized in {"claude", "anthropic"}:
        return "claude"
    raise argparse.ArgumentTypeError(
        "Provider must be 'openai', 'gemini', or 'claude'."
    )


def print_supported_models() -> None:
    print("OpenAI models (OpenAI Compatible Chat Completions):")
    for model in OPENAI_MODELS:
        print(f"  {model}")
    print("Gemini models (OpenAI Compatible Chat Completions):")
    for model in GEMINI_MODELS:
        print(f"  {model}")
    print("Claude models (OpenAI Compatible Chat Completions):")
    for model in CLAUDE_MODELS:
        print(f"  {model}")
    print("Other model IDs may be passed with --provider; availability is server-side.")


def resolve_advanced_model(
    requested_model: Optional[str], requested_provider: Optional[str]
) -> Tuple[str, str]:
    """Resolve a provider and model for the shared OpenAI Compatible endpoint."""
    model_aliases = {
        "gpt": "openai",
        "openai": "openai",
        "gemini": "gemini",
        "google": "gemini",
        "claude": "claude",
        "anthropic": "claude",
        # Keep the old CLI shortcut, but do not route to the old a45 endpoint.
        "claude-a45": "claude",
    }
    provider = requested_provider
    model = requested_model

    if model in model_aliases:
        alias_provider = model_aliases[model]
        if provider is not None and provider != alias_provider:
            raise ValueError(
                f"Model alias {model!r} does not match provider {provider!r}."
            )
        provider = alias_provider
        model = None

    if provider is None and model in OPENAI_MODELS:
        provider = "openai"
    elif provider is None and model in GEMINI_MODELS:
        provider = "gemini"
    elif provider is None and model in CLAUDE_MODELS:
        provider = "claude"
    elif provider is None and model:
        if model.startswith("gpt-"):
            provider = "openai"
        elif model.startswith("gemini-"):
            provider = "gemini"
        elif model.startswith("claude-"):
            provider = "claude"

    if provider is None:
        raise ValueError(
            "Select --provider openai/gemini/claude or pass a known model ID."
        )

    if model is None:
        model = DEFAULT_MODELS[provider]

    return provider, model


def query_robi_api(
    message: str,
    api_key: str,
    API_URL: str,
    api_format: str,
    model: Optional[str] = None,
) -> dict:
    headers = {
        "x-api-key": api_key,
        "Content-Type": "application/json"
    }

    if api_format != "openai-chat-completions":
        raise ValueError(f"Unknown API format: {api_format}")
    if not model:
        raise ValueError("A model is required for the Chat Completions API.")
    payload = {
        "model": model,
        "messages": [
            {"role": "user", "content": message}
        ],
        "stream": False,
    }

    response = None
    try:
        response = requests.post(API_URL, json=payload, headers=headers, timeout=60)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.RequestException as e:
        print(f"[-] API Request failed: {str(e).replace(api_key, '[REDACTED]')}", file=sys.stderr)
        if response is not None and response.text:
            print(
                f"[-] Server Response: {response.text.replace(api_key, '[REDACTED]')}",
                file=sys.stderr,
            )
        sys.exit(1)


def extract_advanced_response_text(result: dict, api_format: str) -> Optional[str]:
    """Extract choices[0].message.content from a Chat Completions response."""
    if not isinstance(result, dict):
        return None

    # Also accept the {"data": ...} wrapper used by other POSTECH API routes.
    if isinstance(result.get("data"), dict):
        result = result["data"]

    if api_format == "openai-chat-completions":
        choices = result.get("choices")
        if not isinstance(choices, list) or not choices:
            return None
        choice = choices[0]
        if not isinstance(choice, dict):
            return None
        message = choice.get("message")
        if not isinstance(message, dict):
            return None
        content = message.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = [
                part["text"]
                for part in content
                if isinstance(part, dict) and isinstance(part.get("text"), str)
            ]
            if parts:
                return "".join(parts)

    return None


def main():
    parser = argparse.ArgumentParser(
        description="CLI client for the Robi G OpenAI Compatible API."
    )

    parser.add_argument(
        "message",
        type=str,
        nargs="?",
        default="안녕하세요",
        help="The prompt/message to send to the LLM."
    )

    parser.add_argument(
        "-k", "--api-key",
        type=str,
        default=os.environ.get("ROBI_API_KEY") or os.environ.get("OPENAI_API_KEY"),
        help="Your API key. Alternatively, set ROBI_API_KEY or OPENAI_API_KEY."
    )

    parser.add_argument(
        "-m", "--model",
        type=str,
        default=None,
        help=(
            "Provider alias (gpt/gemini/claude) or model ID. "
            "All models use the OpenAI Compatible endpoint."
        )
    )

    parser.add_argument(
        "--provider",
        type=parse_provider,
        help="Provider: openai, gemini, or claude. Selects the default model.",
    )

    parser.add_argument(
        "--list-models",
        action="store_true",
        help="List the model IDs embedded in this client and exit."
    )

    parser.add_argument(
        "--raw",
        action="store_true",
        help="Output the raw JSON payload instead of the cleanly formatted message text."
    )

    args = parser.parse_args()

    if args.list_models:
        print_supported_models()
        return

    if not args.api_key:
        print(
            "Error: API key is missing.\n"
            "Provide it using --api-key/-k or set ROBI_API_KEY / OPENAI_API_KEY.",
            file=sys.stderr
        )
        sys.exit(1)

    requested_model = args.model
    if requested_model is None and args.provider is None:
        requested_model = "claude"
    try:
        provider, selected_model_id = resolve_advanced_model(
            requested_model, args.provider
        )
    except ValueError as exc:
        parser.error(str(exc))

    selected_url = API_URL_OPENAI_COMPATIBLE
    api_format = "openai-chat-completions"
    result = query_robi_api(
        args.message,
        args.api_key,
        selected_url,
        api_format,
        model=selected_model_id,
    )

    if args.raw:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        text = extract_advanced_response_text(result, api_format)
        if text is not None:
            print(text)
        else:
            print(
                "[!] Warning: Unexpected Chat Completions response structure. "
                "Falling back to raw JSON.",
                file=sys.stderr,
            )
            print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
