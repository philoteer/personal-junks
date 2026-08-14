#!/usr/bin/env python3
import argparse
import json
import os
import sys
from typing import Optional, Tuple
from urllib.parse import quote

import requests

# API Configuration
API_URL_GPT = "https://genai.postech.ac.kr/agent/api/a1/gpt"
API_URL_Gemini = "https://genai.postech.ac.kr/agent/api/a2/gemini"
API_URL_Claude = "https://genai.postech.ac.kr/agent/api/a3/claude"
# Agent/OpenAPI provider routes for the POSTECH deployment.
API_URL_OPENAI_AGENT = "https://genai.postech.ac.kr/agent/api/a11"
API_URL_GEMINI_AGENT = "https://genai.postech.ac.kr/agent/api/a51"
API_URL_ANTHROPIC_AGENT = "https://genai.postech.ac.kr/agent/api/a45"

# The OpenAI list is the restricted list published by the API guide. The guide
# says that all officially supported Gemini models are available, but does not
# publish a fixed enum, so this is a useful built-in list rather than a server
# discovery result. Other Gemini model IDs can be passed with --provider gemini.
OPENAI_MODELS = (
    "gpt-4.1-mini-gs-2025-04-14",
    "o3-deep-research-gs-2025-06-26",
    "gpt-5.2-gs-2025-12-11",
    "gpt-5.1-gs-2025-11-13",
    "gpt-5-mini-gs-2025-08-07",
    "gpt-5-gs-2025-08-07",
)
GEMINI_MODELS = (
    "gemini-3.7-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.1-pro-preview",
    "gemini-3-flash-preview",
    "gemini-2.5-pro",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
)
CLAUDE_MODELS = (
    "claude-fable-5",
    "claude-opus-5",
    "claude-sonnet-5",
    "claude-haiku-4-5-20251001",
    "claude-opus-4-8",
    "claude-opus-4-7",
    "claude-opus-4-6",
    "claude-sonnet-4-6",
    "claude-opus-4-5-20251101",
    "claude-sonnet-4-5-20250929",
    "claude-haiku-4-5",
    "claude-opus-4-5",
    "claude-sonnet-4-5",
)
DEFAULT_MODELS = {
    "openai": OPENAI_MODELS[0],
    "gemini": GEMINI_MODELS[1],
    "claude": "claude-sonnet-4-6",
}

LEGACY_MODEL_ROUTING = {
    "gpt": (API_URL_GPT, "v1"),
    "gemini": (API_URL_Gemini, "v2"),
    "claude": (API_URL_Claude, "v2"),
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
    print("OpenAI models (a11 Responses API):")
    for model in OPENAI_MODELS:
        print(f"  {model}")
    print("Gemini models (Google Generate Content API; a51):")
    for model in GEMINI_MODELS:
        print(f"  {model}")
    print("  Other official Gemini model IDs may be used with --provider gemini.")
    print("Claude models (a45 Messages API):")
    for model in CLAUDE_MODELS:
        print(f"  {model}")
    print("  Other official Claude model IDs may be used with --provider claude.")


def resolve_advanced_model(
    requested_model: Optional[str], requested_provider: Optional[str]
) -> Tuple[str, str]:
    """Resolve a provider and model for the fixed advanced API routes."""
    model_aliases = {
        "gpt": "openai",
        "openai": "openai",
        "gemini": "gemini",
        "google": "gemini",
        "claude": "claude",
        "anthropic": "claude",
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
            "Select --provider openai/gemini/claude or pass a known advanced "
            "model ID."
        )

    if model is None:
        model = DEFAULT_MODELS[provider]

    # The service documentation explicitly limits OpenAI Responses to this
    # list. Gemini is intentionally not restricted because its guide promises
    # the complete official Gemini model set without enumerating it.
    if provider == "openai" and model not in OPENAI_MODELS:
        raise ValueError(
            f"Unsupported OpenAI model {model!r}. Use --list-models to see the "
            "models published by the service."
        )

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
    
    # Configure payload and headers based on the endpoint's expected format
    if api_format == "v2":
        headers["Authorization"] = api_key
        payload = {"message": message}
    elif api_format == "v1":
        payload = {"message": message}
    elif api_format == "anthropic-messages":
        if not model:
            raise ValueError("A Claude model is required for the Messages API.")
        payload = {
            "model": model,
            "max_tokens": 4096,
            "messages": [
                {"role": "user", "content": message}
            ]
        }
    elif api_format == "openai-responses":
        if not model:
            raise ValueError("An OpenAI model is required for the Responses API.")
        payload = {
            "model": model,
            "input": message,
            "stream": False,
        }
    elif api_format == "gemini-generate-content":
        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": message}],
                }
            ]
        }
    else:
        raise ValueError(f"Unknown API format: {api_format}")
    
    response = None
    try:
        response = requests.post(API_URL, json=payload, headers=headers, timeout=60)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.RequestException as e:
        print(f"[-] API Request failed: {e}", file=sys.stderr)
        if response is not None and response.text:
            print(f"[-] Server Response: {response.text}", file=sys.stderr)
        sys.exit(1)


def extract_advanced_response_text(result: dict, api_format: str) -> Optional[str]:
    """Extract text from the provider response when the API returns JSON."""
    if not isinstance(result, dict):
        return None

    # POSTECH wraps successful Agent/OpenAPI responses in {"data": ...}.
    if isinstance(result.get("data"), dict):
        result = result["data"]

    if api_format == "openai-responses":
        output_text = result.get("output_text")
        if isinstance(output_text, str):
            return output_text

        output_items = result.get("output", [])
        if not isinstance(output_items, list):
            output_items = []
        for output_item in output_items:
            if not isinstance(output_item, dict):
                continue
            for content_item in output_item.get("content", []):
                if isinstance(content_item, dict) and isinstance(
                    content_item.get("text"), str
                ):
                    return content_item["text"]

    if api_format == "gemini-generate-content":
        candidates = result.get("candidates", [])
        if not isinstance(candidates, list):
            candidates = []
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            content = candidate.get("content", {})
            if not isinstance(content, dict):
                continue
            for part in content.get("parts", []):
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    return part["text"]

    if api_format == "anthropic-messages":
        for content_item in result.get("content", []):
            if isinstance(content_item, dict) and isinstance(
                content_item.get("text"), str
            ):
                return content_item["text"]

    return None


def main():
    parser = argparse.ArgumentParser(
        description="CLI client for the Robi G LLM API."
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
        default=os.environ.get("ROBI_API_KEY"),
        help="Your API key. Alternatively, set the ROBI_API_KEY environment variable."
    )

    parser.add_argument(
        "-m", "--model",
        type=str,
        default=None,
        help=(
            "Legacy provider name or advanced model ID. Provider API indices are "
            "selected automatically."
        )
    )

    parser.add_argument(
        "--provider",
        type=parse_provider,
        help=(
            "Provider for the advanced API: openai (a11), gemini (a51), or "
            "claude (a45). "
            "The compatible API index is selected automatically."
        ),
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
            "Provide it using the --api-key/-k flag or set the ROBI_API_KEY environment variable.", 
            file=sys.stderr
        )
        sys.exit(1)

    selected_model = args.model
    selected_model_id = None

    advanced_requested = (
        args.provider is not None
        or args.model is None
        or args.model not in LEGACY_MODEL_ROUTING
    )

    if advanced_requested:
        requested_model = args.model
        if requested_model is None and args.provider is None:
            requested_model = "claude-a45"
        try:
            provider, selected_model_id = resolve_advanced_model(
                requested_model, args.provider
            )
        except ValueError as exc:
            parser.error(str(exc))

        if provider == "openai":
            selected_url = f"{API_URL_OPENAI_AGENT}/openai/responses"
            api_format = "openai-responses"
        elif provider == "gemini":
            encoded_model = quote(selected_model_id, safe="")
            selected_url = (
                f"{API_URL_GEMINI_AGENT}/google/models/"
                f"{encoded_model}:generateContent"
            )
            api_format = "gemini-generate-content"
        else:
            selected_url = f"{API_URL_ANTHROPIC_AGENT}/anthropic/messages"
            api_format = "anthropic-messages"
    else:
        selected_url, api_format = LEGACY_MODEL_ROUTING[selected_model]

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
        if api_format in {
            "openai-responses",
            "gemini-generate-content",
            "anthropic-messages",
        }:
            text = extract_advanced_response_text(result, api_format)
            if text is not None:
                print(text)
            else:
                print(
                    "[!] Warning: Unexpected advanced API response structure. "
                    "Falling back to raw JSON.",
                    file=sys.stderr,
                )
                print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            # Legacy Robi response shape
            if isinstance(result, dict) and "message" in result:
                print(result["message"])
            else:
                print("[!] Warning: 'message' key missing in response. Falling back to raw JSON.", file=sys.stderr)
                print(json.dumps(result, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    main()
