"""Codex UserPromptSubmit advisory. No subprocess, network, logging or mutation."""
from pathlib import Path
import json
import re
import sys

# The hook runs under -ISB. Resolve only the packaged module, never consumer imports.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness import __version__
from harness.ownership import find_task

EVENT = "UserPromptSubmit"
# Fixed text only. Never send prompt fragments, filenames, state contents or IDs to the host.
ADVICE = ("Use the installed harness-devflow:flow Skill for Harness startup or resume. "
          "Only for a bounded read-only question, use status --brief once for saved requirements, "
          "consult harness-devflow:review as needed and skip formal checks and writes. "
          "For authorized work follow the current packet. Respect permissions and other owners.")
INSPECT = ("Read harness-devflow:flow first, then verify the saved goal before judging code. "
           "The CLI is ../../scripts/harness.py relative to that Skill directory. "
           "Only for a bounded read-only question, read once with ")
LIMIT = (". Check the relevant diff against that agreement, not old behavior. "
         "For inspection stop after answering. For authorized work follow the current packet. "
         "This hint grants no permissions.")
NAMED_ADVICE = ("The named task matches active Harness Devflow state in this checkout. " + INSPECT
                + "--repo . --task <named-id> status --brief" + LIMIT)
LOCAL_ADVICE = ("This branch has one active Harness Devflow task. " + INSPECT
                + "--repo . status --brief. If its goal differs, stop and clarify" + LIMIT)
EXCLUDE = re.compile(
    r"ai[-_]devflow|(?:skip|ignore|without|instead of|stop using|(?:do not|don't|never) "
    r"(?:use|start|resume|continue|run|pick up))\s+(?:the\s+)?harness"
    r"|(?:(?:别|不要|不用再|不)(?:再?用|走|启用|使用|启动)|不要(?:继续)?|跳过|忽略|没启用|未启用)\s*(?:这个|当前)?\s*harness"
    r"|(?:别|不要|暂停|先不)(?:继续|恢复|接着)(?!执行|推进|操作|写入)|(?:翻译|译成|文案|解释一下|什么是|概念上|只问|只想了解|原理是什么|如何使用)"
    r"|\bcompare\s+(?:the\s+)?harness\b|\b(?:translate|summarize|test harness|python harness|harness for pytest|release notes|another workflow|other workflow|in jira|another project)\b"
    r"|\b(?:reword|rewrite|paraphrase|example|another day|another time|not now|put off|postpone)\b"
    r"|(?:有啥区别|有什么区别|别碰当前流程|另一个流程|写(?:一份)?(?:简介|介绍)|怎么用)"
    r"|\b(?:onboarding|explaining when|how to use|explain when|do not resume|no retomes)\b"
    r"|(?:再開しない|別の作業|翻訳|説明だけ|不用继续|先不处理|先放下)"
    r"|(?:不再继续|暂停一下|置いといて|使わず|翻成|怎么说|どう言えば)"
    r"|\b(?:sin (?:usar |utilizar )?herramientas|redactar|para luego|otra tarea|set aside|leave it for later|no (?:necesitas|hace falta) leer|sin consultar)\b"
    r"|(?:改写|转述|润色|下次再|改天|暂不|先放着|别管|先搁置|其他项目|另一个项目|其他工作流|别的仓库)"
    r"|\b(?:explain|how|what is)\b[^.!?\n]{0,52}\bharness\b", re.I)
NO_READ = re.compile(
    r"(?:别|不要|不允许|禁止|先不|不准|不用|不能|不可|不得|无需)[^。，,\n]{0,10}(?:读|看|查|翻|访问|打开|工具|扫描|搜索|遍历|使用.{0,5}文件)|仅限对话|只聊天|仅聊天|只用对话"
    r"|(?:不|别)(?:再)?(?:读|访问|探查|看文件|查阅|扫描)|(?:読まない|読まず|見ずに|参照せず|開かず|調べず|ツール禁止|sin leer|sin herramientas|(?:no|ni) (?:uses|leas|abras|consultes))"
    r"|\b(?:(?:do not|don't|without|never|no|must not|cannot|can't)\s+(?:read|check|access|inspect|open|us(?:e|ing)|scan|search|list|look(?:ing)? (?:at|through)|brows|examin|consult)|no (?:tools|file(?:system| system)? access)|chat only|no (?:local )?files?\b)", re.I)
# Exclude quoted instructions and discussion before inferring any local task ownership.
QUOTED = re.compile(r'“[^”]*”|「[^」]*」|‘[^’]*’|"[^"]*"|(?<!\w)\x27[^\x27\n]+\x27(?!\w)')
SELECT = re.compile(r"(?<![a-z0-9_-])harness(?:[ -]devflow)?(?![a-z0-9_-])", re.I)
ACTION = re.compile(
    r"\b(?:use|using|start|begin|resume|continue|pick up|review|inspect|check|run|open|show|draft|status|task|workflow)\b"
    r"|用|按|走|开始|启动|接着|继续|恢复|推进|查看|核对|检查|审查|验收|任务|阶段", re.I)
# Separate intent from the position of the task ID. A named miss must never fall back to a different owner.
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


# A subject may be separated from the verb. Do not treat a pronoun as an ID.
GENERIC = {"the", "this", "our", "my", "that", "previous", "active", "pending", "saved",
           "current", "unfinished", "last", "task", "work", "where", "what", "it", "we",
           "and", "or", "in", "from", "on", "for", "then", "to", "please", "before", "with",
           "by", "of", "without", "is", "as", "but", "again", "here", "now", "coding", "implementation",
           "development", "changes", "testing", "editing", "code", "these", "those", "la", "el", "lo", "esta"}
POSTFIX = re.compile(
    r"(?:\b(?:task|ticket|issue)(?:\s+(?:id|named|called))?|任务(?:名|编号)?|タスク|"
    r"\b(?:tarea|trabajo)(?: (?:pendiente|anterior|actual))? de)\s*[:：#]?\s*`?" + TOKEN, re.I | re.ASCII)
PREVIOUS = re.compile(
    r"(?:上次|刚才|手上|之前|当前|未完成|没做完|刚刚|已保存).{0,16}(?:任务|需求|这单|工作|验收|约定|改动|做到|停在)"
    r"|(?:继续|接着|恢复|续上).{0,12}(?:这单|上次|当前任务|之前的|未完成的|刚才的)"
    r"|\b(?:active|previous|ongoing|current|saved|unfinished|pending|last)\s+(?:task|work|review|ticket)\b"
    r"|\b(?:where (?:did we leave off|we left off)|our acceptance criteria)\b"
    r"|(?:前回|前の|途中の|保存した)(?:の)?(?:作業|タスク|要件)"
    r"|\b(?:tarea|trabajo|revisión) (?:pendiente|anterior|actual)\b", re.I)
RESUMING = re.compile(
    r"上次停|做到哪|还差|约好的|对照|按约定|验收标准|上次的进度"
    r"|\b(?:leave off|remind me|what remains|pick up|resume|continue)\b"
    r"|再開|続き|進捗|retom(?:emos|ar)|reanudar|pendiente", re.I)


# A prior decision or interruption plus a request to retrieve or continue it.
# Pair cues within one language. A time word, a file or a bare action is insufficient.
_CUES = (
    (r"上回|上次|刚才|刚刚|之前|昨天|昨日|当时|前面|手头|先前|保存的|没做完|做到一半|写到一半|断了|中断|断点|存档|留的|没完成",
     r"接着|接上|继续|恢复|续上|往下|进度|到哪|剩下|还差|没过|补齐|做完|收尾|验收|约好|说好|约定|定好|检查点|待办"),
    (r"\b(?:last|yesterday|earlier|previous|unfinished|in progress|still open|interrupted|we (?:left|stopped|saved|agreed)|did we agree|our (?:saved|original))\b",
     r"\b(?:resume|continue|pick up|finish the (?:work|tests|task|implementation)|progress|left off|scope|acceptance|checkpoint|blockers|next step|remaining|what remains|what's left)\b"),
    (r"昨日|前回|さっき|先ほど|途中|前に|中断|保存し|作業中|前の",
     r"どこまで|進捗|残り|決めた|約束|続き|再開|引き継|進め|続け"),
    (r"\b(?:ayer|antes|últim[oa]|anterior|pendientes?|guardamos|acordamos|dejamos|anotamos|a medias|a mitad|interrumpid[oa])\b",
     r"\b(?:retom\w*|reanuda\w*|segu(?:ir|imos)|sigamos|continu\w*|avanzar|recuérdame|qued[ao]|falta\w*|validar)\b"),
)
CHECKPOINTS = tuple((re.compile(anchor, re.I), re.compile(request, re.I))
                    for anchor, request in _CUES)
DIFFERENT = re.compile(r"另一个任务|开个新|新建|换个任务|別のタスク|\b(?:new|different|another) (?:task|project)\b", re.I)
SUBJECT = re.compile(r"\b(?:tests? for|work on|checkpoint for|status of|progress on|sobre|pruebas de)\s+`?"
                     + TOKEN, re.I | re.ASCII)


def _checkpoint(line):
    for anchor, request in CHECKPOINTS:
        past = anchor.search(line)
        if past and (request.search(line, past.end()) or request.search(line, 0, past.start())):
            return True
    return False


def _subject(prompt):
    if DIFFERENT.search(prompt):
        return None, False
    lines = prompt.splitlines()
    checkpoint = any(_checkpoint(line) for line in lines)
    if not (checkpoint or INTENT.search(prompt) or RESUMING.search(prompt)):
        return None, False
    ids = {match[1].lower() for pattern in (NAMED, RESUME, POSTFIX, SUBJECT)
           for match in pattern.finditer(prompt)} - GENERIC
    # In CJK, names can precede the verb or be separated by several words.
    for line in lines:
        if re.search(r"[一-鿿]", line) and (INTENT.search(line) or RESUMING.search(line) or _checkpoint(line)):
            ids.update(s.lower() for s in re.findall(TOKEN, line, re.I | re.ASCII))
    if ids:
        # Two coordinated subjects are not a single owner. Keep verb continuations.
        if len(ids) != 1:
            return None, False
        name = ids.pop()
        other = re.search(r"\b" + re.escape(name) + r"(?: task)?\s+(?:and|or)\s+" + TOKEN,
                          prompt, re.I | re.ASCII)
        if other and other[1].lower() not in {"check", "review", "work", "verify", "show", "tell", "run",
                                            "give", "continue", "finish", "resume", "report", "inspect"}:
            return None, False
        return name, False
    # An unsupported explicit identifier must not turn into an unnamed resume.
    if re.search(r"(?:任务|\btask|\bticket|タスク)\s*[:：#]?\s*`?[a-z0-9-]+[_/][a-z0-9]", prompt, re.I):
        return None, False
    return None, checkpoint or bool(PREVIOUS.search(prompt))


def task_id(prompt):
    return _subject(prompt)[0]


def owns_named_task(cwd, name):
    return find_task(cwd, name) == name


def reply(event):
    if not isinstance(event, dict) or event.get("hook_event_name") != EVENT:
        return {}
    prompt = event.get("prompt")
    if not isinstance(prompt, str) or len(prompt) > 8192:
        return {}
    prompt = re.sub(r"(?<=\w)’(?=\w)", "'", prompt)
    if EXCLUDE.search(prompt) or NO_READ.search(prompt):
        return {}
    # Removing a quoted name can turn a named request into an unrelated implicit resume.
    if any(re.fullmatch(r"[a-zA-Z0-9_./-]+", m[0][1:-1].strip()) for m in QUOTED.finditer(prompt)):
        return {}
    prompt = QUOTED.sub(" ", prompt)
    name, implicit = _subject(prompt)
    explicit = SELECT.search(prompt) and ACTION.search(prompt)
    cwd = event.get("cwd")
    if explicit:
        message = ADVICE
    elif name and owns_named_task(cwd, name):
        message = NAMED_ADVICE
    elif implicit and find_task(cwd):
        message = LOCAL_ADVICE
    else:
        return {}
    return {"hookSpecificOutput": {"hookEventName": EVENT, "additionalContext": message}}


if __name__ == "__main__":
    try:
        raw = sys.stdin.buffer.read(65537)
        # Keep a version marker in the trusted definition even on hosts that normalize paths.
        version_ok = not sys.argv[1:] or sys.argv[1:] == ["--release", __version__]
        result = reply(json.loads(raw)) if version_ok and len(raw) <= 65536 else {}
    except (OSError, ValueError, RecursionError):
        result = {}
    print(json.dumps(result))
