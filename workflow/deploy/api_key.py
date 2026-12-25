"""The Anthropic API key agent task runs sign in with.

A task run `wf agent serve` starts (claude-code, workflow, research and
profiled jobs) runs Claude Code on this key whenever one is found, so it is
billed to the API account rather than to a Claude subscription. The key wins
over a subscription login or CLAUDE_CODE_OAUTH_TOKEN. `wf ai` sessions are
not touched: they keep the Claude Code sign-in.

Where the key comes from, first found wins:
  - ANTHROPIC_API_KEY in the runner's own environment;
  - the Keychain (`wf agent api-key set`).
`agent.api_key: false` in the wf config turns it off, so runs go back to the
subscription.
"""

import os
from typing import Optional

KEYCHAIN_SERVICE = "workflow.anthropic"
KEYCHAIN_USER = "api_key"
ENV_VAR = "ANTHROPIC_API_KEY"
# Credentials Claude Code would use instead of, or ahead of, the key.
OTHER_LOGINS = ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_AUTH_TOKEN")


def stored_key() -> Optional[str]:
    try:
        import keyring
        return keyring.get_password(KEYCHAIN_SERVICE, KEYCHAIN_USER) or None
    except Exception:
        return None


def store_key(key: str) -> None:
    import keyring
    keyring.set_password(KEYCHAIN_SERVICE, KEYCHAIN_USER, key)


def clear_key() -> bool:
    """True if there was one to clear."""
    try:
        import keyring
        keyring.delete_password(KEYCHAIN_SERVICE, KEYCHAIN_USER)
        return True
    except Exception:
        return False


def task_api_key(config: dict) -> Optional[str]:
    """The key task runs use, or None to use the subscription."""
    if (config.get("agent") or {}).get("api_key") is False:
        return None
    return (os.environ.get(ENV_VAR) or "").strip() or stored_key()


def key_source(config: dict) -> str:
    """Where task_api_key's key comes from, for `wf agent api-key status`."""
    if (config.get("agent") or {}).get("api_key") is False:
        return "off (agent.api_key: false)"
    if (os.environ.get(ENV_VAR) or "").strip():
        return f"{ENV_VAR} in this environment"
    if stored_key():
        return "the Keychain"
    return "none: task runs use the Claude subscription"


def agent_env(base: dict, extra: dict) -> dict:
    """The environment a task run's agent starts with: `base` (the runner's)
    with `extra` (the job's) on top. With the key in `extra`, the other
    logins in `base` go, so the key is what Claude Code signs in with."""
    env = {**base, **extra}
    if extra.get(ENV_VAR):
        for name in OTHER_LOGINS:
            if name not in extra:
                env.pop(name, None)
    return env
