"""Small pure routing policy; never starts a model or agent process."""
from __future__ import annotations

import re
from typing import Iterable

TIERS = ("S", "M", "L", "XL")
HIGH_RISK = {
    "authentication": ("auth", "authentication", "login", "credential", "token", "인증"),
    "authorization": ("authoriz", "permission", "access control", "권한"),
    "migration": ("migration", "schema migration", "마이그레이션"),
    "ci_gate": ("ci gate", "pipeline gate", "workflow gate", "ci 게이트", ".github/workflows/"),
    "security_control": ("security control", "integrity control", "security gate", "보안 통제"),
    "sealed_baseline": ("immutable", "sealed baseline", "exit gate", "봉인 기준선"),
    "design_artifact": ("implementation plan", "design document", "다운스트림 구현", "설계 문서"),
}


def _signals(request: str, paths: Iterable[str]) -> list[str]:
    text = (request + " " + " ".join(paths)).lower()
    return [name for name, words in HIGH_RISK.items() if any(w in text for w in words)]


def classify_risk(request: str, paths: Iterable[str] = (), *, changed_text: str = "",
                  learned_rules: Iterable[dict] = ()) -> dict:
    signals = _signals(request, paths)
    actual = re.sub(r"[_-]+", " ", changed_text.lower())
    content_signals = [name for name, words in HIGH_RISK.items()
                       if any(word in actual for word in words)]
    signals = list(dict.fromkeys(signals + content_signals))
    combined = (request + " " + " ".join(paths) + " " + changed_text).lower()
    learned = [f"learned:{rule.get('id')}" for rule in learned_rules
               if isinstance(rule, dict) and rule.get("risk_floor") in {"L", "XL"}
               and isinstance(rule.get("trigger"), str) and rule["trigger"].lower() in combined]
    signals = list(dict.fromkeys(signals + learned))
    return {"level": "HIGH" if signals else "LOW", "signals": signals,
            "reason": "policy_floor" if signals else "no_known_high_risk_signal"}


def choose_model(tier: str, platform: str = "codex") -> dict:
    """Return a descriptive local role mapping, never an invocation instruction."""
    models = {"S": "gpt-6-luna/max", "M": "gpt-6-luna/max",
              "L": "gpt-6.2-sol/high", "XL": "gpt-6.2-sol/high"}
    supported = platform.lower() == "codex"
    return {"platform": platform, "model": models.get(tier) if supported else None,
            "source": "local_policy" if supported else "no_local_mapping",
            "available": supported and tier in models}


def route_task(request: str, paths: Iterable[str] = (), *, size: str | None = None,
               platform: str = "codex", explicit_tier: str | None = None,
               resolved_risk: str | None = None, changed_text: str = "",
               changed_lines: int | None = None, learned_rules: Iterable[dict] = ()) -> dict:
    """Route from inputs and evidence. Unknown risk cannot be silently low."""
    paths = tuple(str(p) for p in paths)
    rules = tuple(learned_rules)
    risk = classify_risk(request, paths, changed_text=changed_text, learned_rules=rules)
    if resolved_risk == "UNKNOWN":
        risk = {"level": "UNKNOWN", "signals": [], "reason": "caller_marked_unresolved"}
    requested = explicit_tier if explicit_tier in TIERS else (size if size in TIERS else "S")
    tier = requested
    count = len(paths)
    if count > 10 or (changed_lines is not None and changed_lines > 1000):
        tier = max(tier, "L", key=TIERS.index)
    elif 2 <= count <= 10:
        tier = max(tier, "M", key=TIERS.index)
    if risk["level"] in {"HIGH", "UNKNOWN"} and TIERS.index(tier) < TIERS.index("L"):
        tier = "L"
    learned_floor = max((rule.get("risk_floor") for rule in rules
                         if isinstance(rule, dict) and rule.get("risk_floor") in {"L", "XL"}
                         and isinstance(rule.get("trigger"), str)
                         and rule["trigger"].lower() in
                         (request + " " + " ".join(paths) + " " + changed_text).lower()),
                        key=TIERS.index, default=None)
    if learned_floor:
        tier = max(tier, learned_floor, key=TIERS.index)
    if requested == "XL":
        tier = "XL"
    plan = tier in {"L", "XL"} or (tier == "M" and _needs_plan(request))
    adversarial = tier in {"L", "XL"} or (tier == "M" and _needs_adversary(request))
    independent_review = tier == "XL"
    return {
        "tier": tier, "requested_tier": requested, "risk": risk,
        "changed_file_count": len(paths), "changed_lines": changed_lines,
        "model": choose_model(tier, platform),
        "decisions": {"plan": plan, "adversarial_review": adversarial,
                      "implementation_agent": False, "independent_review": independent_review,
                      "agent_calls_authorized": False, "full_graph": False},
        "reason": "risk_floor" if tier != requested else "local_size_default",
    }


def _needs_plan(request: str) -> bool:
    text = request.lower()
    return any(x in text for x in ("implementation order", "sequence dependency", "multiple alternatives",
                                   "순서 의존", "복수 대안"))


def _needs_adversary(request: str) -> bool:
    text = request.lower()
    return any(x in text for x in ("external compatibility", "irreversible", "backward compatibility",
                                   "외부 호환성", "비가역"))
