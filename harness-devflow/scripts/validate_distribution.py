#!/usr/bin/env python3
"""Offline package checks. PyYAML is a build dependency, never a runtime import."""
from hashlib import sha256
from pathlib import Path
import json
import re
import sys

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from harness import __version__
from harness.cli import skill_for
from harness.model import STAGES, BUNDLED_CAPABILITIES, validate_config


def check_skill(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        return False
    end = lines.index("---", 1)
    header = "\n".join(lines[1:end])
    try:
        data = yaml.safe_load(header)
        if not isinstance(data, dict) or len(data) != len(yaml.compose(header, Loader=yaml.SafeLoader).value):
            return False  # Duplicate fields are ambiguous across hosts.
    except (yaml.YAMLError, RecursionError):
        return False
    name, description = data.get("name"), data.get("description")
    return (name == path.parent.name and len(name) <= 64
            and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name)
            and isinstance(description, str) and bool(description.strip()) and len(description) <= 1024
            and any(line.strip() for line in lines[end + 1:]))


def validate(root=ROOT):
    errors = []
    try:
        manifest = json.loads((root / ".codex-plugin/plugin.json").read_text())
    except (OSError, ValueError) as exc:
        return [f"Cannot load Codex manifest: {exc}"]
    if not isinstance(manifest, dict) or not all(isinstance(manifest.get(k), str) for k in ("name", "version")):
        return ["Invalid Codex manifest name or version"]
    name, version = manifest["name"], manifest["version"]
    if manifest.get("skills") not in ("./skills/", "./skills") or not (root / "skills").is_dir():
        errors.append("Codex manifest must discover the packaged ./skills/ directory")
    for entry in ("scripts/harness.py", "harness/cli.py", "harness/ownership.py", "harness/go_contracts.go", "dsh/index.js"):
        path = root / entry
        if not path.is_file() or not path.stat().st_size or not path.resolve().is_relative_to(root.resolve()):
            errors.append(f"Missing or invalid runtime file: {entry}")
    cache_layout = root.name == version and root.parent.name == name
    if root.name != name and not cache_layout:
        errors.append("Expected plugin source directory or Codex name/version cache layout")
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:\+codex\.[A-Za-z0-9.-]+)?", version):
        errors.append("Expected release semver with optional Codex cachebuster")
    route = root / "hooks/codex.json"
    script = root / "scripts/prompt_route.py"
    expected_route = {"hooks": {"UserPromptSubmit": [{"hooks": [{
        "type": "command", "command": 'python3 -ISB "${PLUGIN_ROOT}/scripts/prompt_route.py" --release ' + __version__,
        "timeout": 2}]}]}}
    try:
        if (manifest.get("hooks") != "./hooks/codex.json" or route.resolve() != root.resolve() / "hooks/codex.json"
                or script.resolve() != root.resolve() / "scripts/prompt_route.py" or not script.is_file()
                or json.loads(route.read_text(encoding="utf-8")) != expected_route):
            errors.append("Unexpected prompt hook contract")
    except (OSError, ValueError, RuntimeError) as error:
        errors.append(f"Cannot validate prompt hook: {error}")
    expected = {skill_for(stage) for stage in STAGES} | {"flow"} | BUNDLED_CAPABILITIES
    actual = {p.parent.name for p in (root / "skills").glob("*/SKILL.md")}
    if actual != expected:
        errors.append(f"Skill routing mismatch: expected {expected}, found {actual}")
    for path in (root / "skills").glob("*/SKILL.md"):
        if not path.resolve().is_relative_to(root.resolve()) or not check_skill(path):
            errors.append(f"Invalid skill discovery frontmatter: {path}")
    for path in root.rglob("*.md"):
        if any(p in {".git", "dist", ".harness"} for p in path.relative_to(root).parts):
            continue
        text = path.read_text()
        if "[TODO:" in text:
            errors.append(f"Unfinished scaffold marker: {path}")
        for target in re.findall(r"\[[^\]]*\]\(([^)]+)\)", text):
            if target.startswith(("http:", "https:", "codex:", "#")):
                continue
            target = target.split("#", 1)[0]
            if not (path.parent / target).exists():
                errors.append(f"Broken link in {path.relative_to(root)}: {target}")
    for path in (root / "examples").glob("*.json"):
        try:
            validate_config(json.loads(path.read_text()))
        except Exception as error:
            errors.append(f"Invalid example {path.name}: {error}")
    for name, files in {
        "brownfield-recon": ["scripts/collect_evidence.py", "references/report-contract.md", "references/search-playbook.md"],
        "server-tech-design": ["references/section-guide.md", "references/writing-style.md", "references/review-checklist.md", "references/template.md"],
    }.items():
        for file in files:
            if not (root / "skills" / name / file).is_file():
                errors.append(f"Missing bundled capability resource: {name}/{file}")
    errors.extend(bundled_drift(root))
    return errors


def skill_files(directory):
    return {str(p.relative_to(directory)): p.read_bytes() for p in directory.rglob("*")
            if p.is_file() and p.name != ".DS_Store" and "__pycache__" not in p.parts}


def package_digest(root):
    """Hash shared file names and bytes. Host-only overrides are verified separately."""
    files = {}
    for path in root.rglob("*"):
        relative = path.relative_to(root)
        if (relative.parts[0] in {".git", ".harness", "dist", ".claude-plugin"}
                or "__pycache__" in relative.parts or path.name == ".DS_Store"):
            continue
        if path.is_file():
            files[relative.as_posix()] = sha256(path.read_bytes()).hexdigest()
    return sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def bundled_drift(root):
    """Check packaged bytes against provenance and available standalone sources."""
    manifest = root / "references/bundled-skill-origins.json"
    try:
        provenance = json.loads(manifest.read_bytes())
    except (OSError, ValueError):
        return ["Cannot read bundled-skill-origins.json"]
    recorded = provenance.get("original_files") if isinstance(provenance, dict) else None
    if not isinstance(recorded, dict) or set(recorded) != BUNDLED_CAPABILITIES:
        return ["Bundled skill provenance does not list the expected capabilities"]

    errors = []
    for name in sorted(BUNDLED_CAPABILITIES):
        bundled = skill_files(root / "skills" / name)
        expected = recorded[name]
        if not isinstance(expected, dict):
            errors.append(f"Invalid bundled {name} hash entries")
        else:
            for path in sorted(bundled.keys() ^ expected.keys()):
                errors.append(f"Bundled {name} hash entries differ from packaged files: {path}")
            for path in sorted(bundled.keys() & expected.keys()):
                if sha256(bundled[path]).hexdigest() != expected[path]:
                    errors.append(f"Bundled {name} hash mismatch: {path}")
        standalone = root.parent / name
        if not standalone.is_dir():
            continue
        source = skill_files(standalone)
        for path in sorted(set(bundled) ^ set(source)):
            errors.append(f"Bundled {name} differs from standalone copy: {path} exists on one side only")
        for path in sorted(set(bundled) & set(source)):
            if bundled[path] != source[path]:
                errors.append(f"Bundled {name} differs from standalone copy: {path}")
    return errors


if __name__ == "__main__":
    found = validate()
    result = {"status": "failed" if found else "passed", "errors": found}
    if not found:
        result["package_sha256"] = package_digest(ROOT)
    print(json.dumps(result, indent=2))
    sys.exit(bool(found))
