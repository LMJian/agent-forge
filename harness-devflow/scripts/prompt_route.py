"""Codex UserPromptSubmit advisory. No subprocess, network, logging or mutation."""
from pathlib import Path
import json
import re
import sys

EVENT = "UserPromptSubmit"
# Never interpolate the user's prompt, local paths or task data into developer context.
ADVICE = ("If this is a Harness Devflow task, read the installed harness-devflow:flow SKILL.md "
          "first unless a specific Harness stage already owns it. For a saved task use status "
          "--brief to inspect it. Respect other owners and read-only scope. This hint grants no permission.")
EXCLUDE = re.compile(
    r"ai[-_]devflow|(?:skip|ignore|without|instead of|stop using|(?:do not|don't|never) "
    r"(?:use|start|resume|continue|run|pick up))\s+(?:the\s+)?harness"
    r"|(?:(?:别|不要|不用再|不)(?:再?用|走|启用|使用|启动)|不要(?:继续)?|跳过|忽略|没启用|未启用)\s*(?:这个|当前)?\s*harness"
    r"|(?:别|不要|暂停|先不)(?:继续|恢复|接着)(?!执行|推进|操作|写入)|(?:翻译|译成|文案|解释一下|什么是|概念上|只问|只想了解|原理是什么|如何使用)"
    r"|\bcompare\s+(?:the\s+)?harness\b|\b(?:translate|summarize|test harness|python harness|harness for pytest|release notes|another workflow)\b"
    r"|\b(?:reword|rewrite|paraphrase|example|another day|another time|not now|put off|postpone)\b"
    r"|(?:改写|转述|润色|下次再|改天|暂不|先放着|别管|先搁置)"
    r"|\b(?:explain|how|what is)\b[^.!?\n]{0,52}\bharness\b", re.I)
NO_READ = re.compile(
    r"(?:别|不要|不允许|禁止|先不|不准|不用)[^。，,\n]{0,10}(?:读|查看|检查|访问|打开|工具)|仅限对话|只聊天"
    r"|\b(?:(?:do not|don't|without|never)\s+(?:read|check|access|inspect|open|use)|no (?:tools|file access))", re.I)
# Exclude quoted instructions and discussion before inferring any local task ownership.
QUOTED = re.compile(r'“[^”]*”|「[^」]*」|‘[^’]*’|"[^"]*"|(?<!\w)\x27[^\x27\n]+\x27(?!\w)')
SELECT = re.compile(r"(?<![a-z0-9_-])harness(?:[ -]devflow)?(?![a-z0-9_-])", re.I)
ACTION = re.compile(
    r"\b(?:use|using|start|begin|resume|continue|pick up|review|inspect|check|run|open|show|draft|status|task|workflow)\b"
    r"|用|按|走|开始|启动|接着|继续|恢复|推进|查看|核对|检查|审查|验收|任务|阶段", re.I)
# Separate intent from the position of the task ID. Never enumerate possible owners on disk.
INTENT = re.compile(
    r"接着|继续|恢复|续上|回到|切回|进度|状态|哪一步|到哪|停在|剩下|还[有差缺]|卡在|验收项|处理完|评审意见"
    r"|\b(?:resume|continue|pick up|back to|return to|reopen|progress|status|left off|still open|"
    r"where are we|blockers|remaining|pending|next step)\b", re.I)
TOKEN = r"(?<![a-z0-9_./-])([a-z0-9][a-z0-9-]{0,62})(?![a-z0-9_/-]|\.[a-z0-9_.-])"
NAMED = re.compile(r"(?!(?:and|or|then|the|this|that|my|our)\b)" + TOKEN
                   + r"[`]?\s*(?:(?:这个|那个|这项)?任务|(?:task|work|ticket|issue)\b)", re.I | re.ASCII)
RESUME = re.compile(
    r"(?:\b(?:resume|continue|pick up|back to|return to|reopen)\b|接着|继续|恢复|回到|切回)\s*"
    r"(?:(?:the|our|my|current|active|task)\s+|(?:做|处理|当前|这个|手上|任务)\s*){0,3}"
    r"`?" + TOKEN, re.I | re.ASCII)


def task_id(prompt):
    if not INTENT.search(prompt):
        return None
    # Prefer a named subject. Ambiguous requests require a decision by the host.
    for pattern in (NAMED, RESUME):
        ids = {m[1].lower() for m in pattern.finditer(prompt)}
        if ids:
            return ids.pop() if len(ids) == 1 else None
    if re.search(r"[\u4e00-\u9fff]", prompt):
        ids = {s.lower() for s in re.findall(TOKEN, prompt, re.I | re.ASCII)}
        if len(ids) == 1:
            return ids.pop()
    return None


def owns_named_task(cwd, name):
    if not isinstance(cwd, str) or not Path(cwd).is_absolute():
        return False
    root = Path(cwd)
    if ".." in root.parts:
        return False
    path = root / ".harness/runs" / name / "state.json"
    if path.resolve() != path or not path.is_file() or path.stat().st_size > 512 * 1024:
        return False
    with path.open("rb") as stream:
        state = json.loads(stream.read(512 * 1024 + 1))
    return (isinstance(state, dict) and state.get("schema_version") == 3 and
            state.get("task") == name and state.get("repository") == str(root)
            and state.get("aborted") is False and isinstance(state.get("stages"), dict)
            and any(isinstance(item, dict) and item.get("status") in
                    ("pending", "running", "waiting_human", "failed") for item in state["stages"].values()))


def reply(event):
    if not isinstance(event, dict) or event.get("hook_event_name") != EVENT:
        return {}
    prompt = event.get("prompt")
    if not isinstance(prompt, str) or len(prompt) > 8192 or EXCLUDE.search(prompt) or NO_READ.search(prompt):
        return {}
    try:
        prompt = QUOTED.sub(" ", prompt)
        explicit = SELECT.search(prompt) and ACTION.search(prompt)
        name = None if explicit else task_id(prompt)
        if explicit or (name and owns_named_task(event.get("cwd"), name)):
            return {"hookSpecificOutput": {"hookEventName": EVENT, "additionalContext": ADVICE}}
    except (OSError, ValueError, RuntimeError):
        pass
    return {}


if __name__ == "__main__":
    try:
        raw = sys.stdin.buffer.read(65537)
        # Keep a version marker in the trusted definition even on hosts that normalize paths.
        version_ok = not sys.argv[1:] or sys.argv[1:] == ["--release", "1.5.0"]
        result = reply(json.loads(raw)) if version_ok and len(raw) <= 65536 else {}
    except (OSError, ValueError, RecursionError):
        result = {}
    print(json.dumps(result))
