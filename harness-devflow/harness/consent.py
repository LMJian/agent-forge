"""Host-verified release and deployment decisions. Free text cannot grant consent."""
from __future__ import annotations

from datetime import datetime, timezone
import re

from .model import digest, nonempty, require


def decision_template(state, action, deployment):
    release = state["stages"]["release"]
    context = {"repository": state["repository"], "branch": state["branch"], "task": state["task"],
               "action": action, "epoch": state["stages"][action]["epoch"], "head": release["head"],
               "packet": release["approval_digest"], "deployment": deployment}
    if action == "deploy":
        context["approval"] = release["approval"]
    return {"action": action, "binding": digest(context), "deployment": deployment,
            "status": "pending", "actor": "", "source": ""}


def _timestamp(value):
    try:
        stamp = datetime.fromisoformat(nonempty(value, "decision.expires_at").replace("Z", "+00:00"))
    except ValueError:
        stamp = None
    require(stamp and stamp.tzinfo, "Use an ISO 8601 decision.expires_at with a time zone")
    return stamp


def decision_time():
    # Receipt timestamps must preserve the precision of sub-second deadlines.
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def check_expiry(decision, at=None):
    if "expires_at" in decision:
        require(_timestamp(decision["expires_at"]) > _timestamp(at or decision_time()), "Decision expired")


def release_decision(note, *, decision=None, expected=None, actor=None, at=None, execute=False):
    """Check an explicit decision against the exact packet. The host authenticates its source."""
    require(isinstance(decision, dict) and expected, "Supply --decision from the current decision_template")
    require(decision.get("status") == "approved", "Only an explicit approved decision permits this action")
    require(set(decision) - {"expires_at"} == set(expected) and
            all(decision[k] == expected[k] for k in ("action", "binding", "deployment")),
            "Decision fields, action, scope or binding differ from the current decision_template")
    nonempty(decision["actor"], "decision.actor")
    require(actor is None or decision["actor"] == actor, "Decision actor does not match --actor")
    source = nonempty(decision["source"], "decision.source").strip().casefold()
    require(source not in {"unknown", "none", "pending", "n/a", "..."},
            "Provide a verifiable reference to the actual decision source")
    check_expiry(decision, at)

    # Reject obvious contradictions even when the host accidentally labels them approved.
    # A separate restriction on another action is compatible with the selected one.
    text = nonempty(note, "actual decision").strip().casefold().rstrip(".。!！")
    if text in {"确认", "同意", "批准", "可以", "yes", "ok", "approved"}:
        return  # A direct reply to the exact, displayed action and scope.
    other = r"push|推送" if execute else r"deploy|部署|上线"
    text = re.sub(rf"[,，;；]\s*(?:do not |don't |先不要|暂不|不要|禁止)(?:{other})$", "", text)
    # A restriction to this exact action still needs to pass the scope check below.
    if execute:
        text = re.sub(r"^only (?=deploy\b)", "", text)
        if text.startswith("deploy "):
            text = text.removesuffix(" only")
    elif text.startswith("approve "):
        text = text.removesuffix(" only")
    require(not re.search(r"[?？不未勿别撤等待]|暂(?!存)|拒绝|取消|禁止|没有|尚无|如果|若|假如|只有|仅当|除非|之后|通过后|暂停|推迟|延后|再部署|再上线|"
                          r"\b(?:no|not|never|pending|awaiting|waiting|if|unless|until|after|once|only|"
                          r"reject\w*|declin\w*|denied|cancel\w*|revoke\w*|withdraw\w*|pause\w*|postpone\w*|defer\w*|hold|when)\b|n't\b", text),
            "A refusal, conditional or pending decision cannot authorize release or deployment")
    if execute:
        text = re.sub(r"(?:发布|部署|上线)(?:方案|计划|材料|清单|申请|状态)", "", text)
        intent = r"部署|执行|上线|发布|\b(?:deploy|execute|publish|ship|roll out)\b"
        # Catch the common case of a copied template paired with a different explicit command.
        command = re.fullmatch(r"deploy (?:([\w./-]+) )?([\w./-]+) to ([\w./-]+)", text)
        if command:
            target, version, environment = command.groups()
            scope = expected["deployment"]
            subject = scope["target"].casefold()
            approved_version = scope["version"].casefold()
            require((not target or target == subject) and environment == scope["environment"].casefold() and
                    (version == approved_version or (not target and version == subject)),
                    "Deployment instruction conflicts with decision scope")
    else:
        require(not re.search(r"推送|合并|提[交审]|\b(?:push|merge|review)\b", text) or
                re.search(r"发布|上线|\b(?:release|readiness)\b", text),
                "Consent to a different action cannot authorize a release")
        intent = r"批准|同意|确认|授权|可以|\b(?:approve[ds]?|accept|authorize|yes|ok|go ahead)\b"
    require(re.search(intent, text), "Quote the affirmative decision for this specific action")
