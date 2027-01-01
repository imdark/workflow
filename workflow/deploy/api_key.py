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
subscription. `agent.credential_proxy: true` gives the run a placeholder in
the key's place, and a local proxy adds the key (credential_proxy.py).

The key's balance is prepaid and separate from the subscription. A run the
API refuses with "Credit balance is too low" goes on with the subscription
(job_exec.run), and the runs after it skip the key for CREDIT_RETRY_SECONDS:
on 2026-12-28 the balance ran out and every task run failed while the
subscription still worked.
"""

import os
import re
import time
from pathlib import Path
from typing import Optional

KEYCHAIN_SERVICE = "workflow.anthropic"
KEYCHAIN_USER = "api_key"
ENV_VAR = "ANTHROPIC_API_KEY"
# Credentials Claude Code would use instead of, or ahead of, the key.
OTHER_LOGINS = ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_AUTH_TOKEN")
# How long runs skip a key found out of credit before one tries it again.
CREDIT_RETRY_SECONDS = 30 * 60
# Holds the time the key is skipped until. A file, as each run is its own process.
OUT_OF_CREDIT_FILE = Path.home() / ".wf" / "agent-api-key-out-of-credit"


def is_out_of_credit(text: Optional[str]) -> bool:
    """Whether a run's error is the API account's balance, as the API words it."""
    return bool(text and re.search(r"credit balance is too low", text, re.I))


def mark_out_of_credit(now: Optional[float] = None) -> None:
    try:
        OUT_OF_CREDIT_FILE.parent.mkdir(parents=True, exist_ok=True)
        OUT_OF_CREDIT_FILE.write_text(
            str((time.time() if now is None else now) + CREDIT_RETRY_SECONDS))
    except OSError:
        pass  # The next run finds out for itself.


def skipped_until(now: Optional[float] = None) -> Optional[float]:
    """When the key is next tried, while it is skipped for its balance."""
    try:
        until = float(OUT_OF_CREDIT_FILE.read_text().strip())
    except (OSError, ValueError):
        return None
    return until if until > (time.time() if now is None else now) else None


def _forget_out_of_credit() -> None:
    try:
        OUT_OF_CREDIT_FILE.unlink()
    except OSError:
        pass


def stored_key() -> Optional[str]:
    try:
        import keyring
        return keyring.get_password(KEYCHAIN_SERVICE, KEYCHAIN_USER) or None
    except Exception:
        return None


def store_key(key: str) -> None:
    import keyring
    keyring.set_password(KEYCHAIN_SERVICE, KEYCHAIN_USER, key)
    # A key just set is tried at once.
    _forget_out_of_credit()


def clear_key() -> bool:
    """True if there was one to clear."""
    _forget_out_of_credit()
    try:
        import keyring
        keyring.delete_password(KEYCHAIN_SERVICE, KEYCHAIN_USER)
        return True
    except Exception:
        return False


def task_api_key(config: dict) -> Optional[str]:
    """The key task runs use, or None to use the subscription: with no key,
    or while one found out of credit is skipped."""
    if (config.get("agent") or {}).get("api_key") is False:
        return None
    if skipped_until():
        return None
    return (os.environ.get(ENV_VAR) or "").strip() or stored_key()


def key_source(config: dict) -> str:
    """Where task_api_key's key comes from, for `wf agent api-key status`."""
    if (config.get("agent") or {}).get("api_key") is False:
        return "off (agent.api_key: false)"
    if (os.environ.get(ENV_VAR) or "").strip():
        source = f"{ENV_VAR} in this environment"
    elif stored_key():
        source = "the Keychain"
    else:
        return "none: task runs use the Claude subscription"
    until = skipped_until()
    if until:
        return (f"the Claude subscription until {time.strftime('%H:%M', time.localtime(until))}: "
                f"the key ({source}) was out of credit")
    from workflow.deploy import credential_proxy
    if credential_proxy.enabled(config):
        return f"{source}, added by a local proxy (agent.credential_proxy: true)"
    return source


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
