#!/usr/bin/env python3
"""Validate the distributable without relying on an installed host or third-party libs."""
from hashlib import sha256
from pathlib import Path
import json
import re
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from harness.cli import skill_for
from harness.model import STAGES, BUNDLED_CAPABILITIES, validate_config


def validate(root=ROOT):
    errors = []
    manifest = json.loads((root / ".codex-plugin/plugin.json").read_text())
    name, version = manifest["name"], manifest["version"]
    cache_layout = root.name == version and root.parent.name == name
    if root.name != name and not cache_layout:
        errors.append("Expected plugin source directory or Codex name/version cache layout")
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:\+codex\.[A-Za-z0-9.-]+)?", version):
        errors.append("Expected release semver with optional Codex cachebuster")
    if "hooks" in manifest:
        errors.append("Unsupported Codex manifest hooks field")
    expected = {skill_for(stage) for stage in STAGES} | {"flow"} | BUNDLED_CAPABILITIES
    actual = {p.parent.name for p in (root / "skills").glob("*/SKILL.md")}
    if actual != expected:
        errors.append(f"Skill routing mismatch: expected {expected}, found {actual}")
    for path in (root / "skills").glob("*/SKILL.md"):
        text = path.read_text()
        if not text.startswith(f"---\nname: {path.parent.name}\n") or "\ndescription: " not in text:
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
    print(json.dumps({"status": "failed" if found else "passed", "errors": found}, indent=2))
    sys.exit(bool(found))
