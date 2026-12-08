"""Where the AI is used, as the admin console shows it: one on/off switch and one optional model per activity.

Prompt names start with their activity (`a3.extract_bid` belongs to `a3`), so the router applies the switch and the
model choice to every call without the agents knowing. Off means the activity uses its built-in rules instead.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Activity:
    key: str          # prompt-name prefix
    label: str        # what the owner reads in the console
    switch: str       # runtime_config key of the on/off switch
    when_off: str     # what happens when the switch is off
    env: str | None = None      # environment variable that supplies the default (console wins)
    default: bool = True


ACTIVITIES: tuple[Activity, ...] = (
    Activity("a3", "Bid leveling: reading and comparing bids", "ai.use.a3",
             "Bids are read with built-in rules (fine for clear, typed bids; weaker on scans and odd layouts)."),
    Activity("parsing", "Reading scanned pages and drawings", "ai.use.parsing", "Only typed text is read; scanned pages are skipped."),
    Activity("a1", "Intake: sorting incoming emails", "ai.use.a1", "Emails are sorted with built-in rules (package reference, sender)."),
    Activity("a2", "Vendor trust: supplier-check email drafts", "agents.A2.ai_email_drafts", "Ready-made email templates are used."),
    Activity("a2web", "Vendor trust: checking suppliers on the web", "ai.use.a2web",
             "Suppliers are checked against free registers and their documents only.", env="SUPPLIER_WEB_RESEARCH", default=False),
    Activity("a4", "Submittal check: reading datasheets", "ai.use.a4", "Datasheets are checked with built-in rules."),
    Activity("a6", "Global watch: sorting world news", "agents.A6.use_ai", "News is sorted with built-in keyword rules."),
    Activity("a7", "Delivery risk: plain-words summaries", "ai.use.a7", "A fixed summary is written from the numbers."),
    Activity("a8", "Alternatives: reading product datasheets", "ai.use.a8", "Datasheets are read with built-in rules."),
    Activity("ask", "Ask AI assistant", "ai.use.ask", "The assistant answers from built-in searches only."),
    Activity("common", "Assistant memory (summing up long chats)", "ai.use.common", "Older chat turns are trimmed instead."),
    Activity("a9", "Supplier search: AI web search", "ai.use.a9", "Only free company registers are searched."),
)
BY_KEY: dict[str, Activity] = {a.key: a for a in ACTIVITIES}
# Switches that already existed (default off to save cost); every other activity is on by default.
OWN_SWITCH = {a.switch for a in ACTIVITIES if not a.switch.startswith("ai.use.")}


def activity_of(prompt_name: str) -> Activity | None:
    return BY_KEY.get(prompt_name.split(".", 1)[0])


def _rc(key: str) -> Any:
    from app import runtime_config
    return runtime_config.get(None, key)


def truthy(value: Any) -> bool:
    """A console switch (true/false) or an environment default ('on', 'true', '1', 'yes')."""
    if isinstance(value, str):
        return value.strip().lower() in ("on", "true", "1", "yes")
    return bool(value)


def switch_on(key: str) -> bool:
    """Whether the activity `key` (for example 'a9') may use the AI right now."""
    act = BY_KEY.get(key)
    return act is not None and truthy(_rc(act.switch))


def is_on(prompt_name: str) -> bool:
    """False when the console switched this activity's AI off (the caller falls back to its rules)."""
    act = activity_of(prompt_name)
    if act is None or act.switch in OWN_SWITCH:      # A2 and A6 check their own switch where they call the AI
        return True
    return truthy(_rc(act.switch))


def model_for(prompt_name: str) -> str:
    """The model the console picked for this activity, or '' to use the model for the prompt's role."""
    act = activity_of(prompt_name)
    return str(_rc(f"ai.activity_model.{act.key}") or "").strip() if act else ""
