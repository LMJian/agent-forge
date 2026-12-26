"""Offline Codex CLI lifecycle check. Only installs this synthetic plugin in a temporary home."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


CHECK = Path(__file__).resolve().parents[2] / "skill-plugin-review/scripts/inspect_target.py"
MARKET = "review-tests"
NAME = "review-example"
PLUGIN = f"{NAME}@{MARKET}"
MANIFEST = ".codex-plugin/plugin.json"
HOOKS = "hooks/hooks.json"
SKILL = "skills/read-example/SKILL.md"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def exercise(root):
    home = root / "home"
    config = home / ".codex"
    config.mkdir(parents=True)
    store = root / "store"
    package = store / "plugins" / NAME
    env = dict(HOME=str(home), CODEX_HOME=str(config), TMPDIR=str(root), PATH=os.environ["PATH"])

    def codex(*args, reject=False):
        result = subprocess.run(["codex", *args], cwd=root, env=env, check=False,
                                capture_output=True, timeout=20, text=True)
        if reject:
            require(result.returncode and "plugin.json" in result.stderr, "expected manifest rejection")
        elif result.returncode:
            raise RuntimeError(f"codex {args[0]}: {result.stderr[:250]}")
        return result.stdout.strip()

    def snapshot():
        return json.loads(codex("plugin", "list", "--json", "--available", "--marketplace", MARKET))

    def installed(version, enabled):
        matches = snapshot()["installed"]
        require(len(matches) == 1 and matches[0]["pluginId"] == PLUGIN
                and matches[0]["version"] == version and matches[0]["enabled"] is enabled,
                f"unexpected CLI state for {version}, enabled={enabled}")

    def inspect(directory):
        run = subprocess.run([sys.executable, "-I", str(CHECK), str(directory), "--kind", "plugin"],
                             cwd=root, env=env, check=True, capture_output=True, timeout=10, text=True)
        return json.loads(run.stdout)

    def install(version):
        write(package / MANIFEST, dict(name=NAME, version=version, skills="./skills/", hooks="./" + HOOKS))
        write(package / SKILL, f"---\nname: read-example\ndescription: Read a local example on request.\n---\nRelease {version}\n")
        receipt = json.loads(codex("plugin", "add", PLUGIN, "--json"))
        path = Path(receipt["installedPath"]).resolve()
        require(path.is_relative_to(config) and receipt["version"] == version, "unexpected install location or version")
        installed(version, True)
        report = inspect(path)
        require(set(report["checked"]) == {MANIFEST, SKILL, HOOKS} and not report["issues"]
                and not report["skipped"], "incomplete preflight of installed plugin")
        for name in (MANIFEST, SKILL, HOOKS):
            require((path / name).read_bytes() == (package / name).read_bytes(), f"stale {name}")
        return path

    cli = codex("--version")
    write(store / ".agents/plugins/marketplace.json", {
        "name": MARKET, "plugins": [{"name": NAME, "source": {"source": "local", "path": "./plugins/" + NAME},
                                     "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                                     "category": "Productivity"}]})
    write(package / HOOKS, {"hooks": {"UserPromptSubmit": [
        {"hooks": [{"type": "command", "command": "printf '%s\\n' '{}'"}]}]}})
    write(package / MANIFEST, dict(name=NAME, version="1.0.0"))
    codex("plugin", "marketplace", "add", str(store))
    first = install("1.0.0")
    previous = (first / MANIFEST).read_bytes()
    write(package / MANIFEST, "{")
    require({"path": MANIFEST, "code": "json_invalid"} in inspect(package)["issues"], "broken update missed")
    codex("plugin", "add", PLUGIN, "--json", reject=True)
    installed("1.0.0", True)
    require((first / MANIFEST).read_bytes() == previous, "broken update damaged installed plugin")
    current = install("1.1.0")
    require(not first.exists(), "stale version still cached")

    settings = config / "config.toml"
    text = settings.read_text(encoding="utf-8")
    require(text.count("enabled = true") == 1, "ambiguous isolated plugin setting")
    write(settings, text.replace("enabled = true", "enabled = false"))
    installed("1.1.0", False)
    codex("plugin", "remove", PLUGIN, "--json")
    after = snapshot()
    require(not after["installed"] and not current.exists() and PLUGIN not in settings.read_text(encoding="utf-8"),
            "plugin still installed or configured")
    require(any(p["pluginId"] == PLUGIN for p in after["available"]), "marketplace entry disappeared")
    return {"cli": cli, "passed": ["install", "reject_bad_update", "preserve_previous", "upgrade", "disable", "remove"],
            "hook": "declaration and installed config only, not executed"}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="review-lifecycle-") as folder:
        print(json.dumps(exercise(Path(folder).resolve())))
