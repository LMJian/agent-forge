"""Read-only, bounded checks of package metadata. No target code is imported."""
import argparse
from itertools import islice
import json
import os
from pathlib import Path
import re
import stat

try:
    import yaml
except ImportError:
    yaml = None

MAX_BYTES, MAX_ENTRIES = 128 * 1024, 24
MANIFESTS = ("plugin.json", ".codex-plugin/plugin.json", ".claude-plugin/plugin.json")
SCHEMA_BASE = "https://agent-plugins.org/schemas/1.1.0/"
PORTABLE_FIELDS = set(("$schema name displayName version description author homepage repository "
                       "license privacyPolicyUrl termsOfServiceUrl keywords extensions").split())


class DuplicateKey(ValueError):
    pass


def unique_mapping(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise DuplicateKey
    return fields


if yaml:
    class HeaderLoader(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            fields = super().construct_mapping(node, deep=deep)
            if len(fields) != len(node.value):
                raise DuplicateKey
            return fields


def resource_links(body):
    """Simple, package-local inline links only. Leave other Markdown to the reviewer."""
    fence = None
    for line in body.splitlines():
        line = re.sub(r"^(?: {0,3}>[ \t]?)+", "", line)
        if fence:
            if len(line.strip()) >= len(fence) and not line.strip().strip(fence[0]):
                fence = None
            continue
        opening = re.match(r" {0,3}(`{3,}|~{3,})", line)
        if opening:
            fence = opening[1]
        elif not line.startswith(("    ", "\t")):
            line = re.sub(r"(`+)[^`]*?\1", "", line)
            yield from re.findall(
                r"(?<!\\)\[[^\[\]]*\]\((?:\./)?((?:references|scripts|assets)/[\w./-]+)(?:#[^\s)]*)?\)", line)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--kind", required=True, choices=("skill", "plugin"))
    args = parser.parse_args()
    source = args.path.absolute()
    skill = args.kind == "skill"
    explicit = source.name == ("SKILL.md" if skill else "plugin.json")
    root = source.parent if explicit else source
    if explicit and not skill and root.name in (".codex-plugin", ".claude-plugin"):
        root = root.parent
    result = dict(kind=args.kind, profiles=[], checked=[], issues=[], skipped=[])

    def report(path, code, group="skipped"):
        item = dict(path=str(path.relative_to(root))[:120], code=code)
        if item not in result[group]:
            result[group].append(item)

    def entry(path, directory=False, missing_ok=True):
        # Check every package component before descending, including hidden parents.
        current = root
        try:
            for part in (".", *path.relative_to(root).parts):
                current /= part
                mode = current.lstat().st_mode
                if stat.S_ISLNK(mode):
                    return report(current, "symlink")
                if not (stat.S_ISDIR(mode) if current != path or directory else stat.S_ISREG(mode)):
                    if not missing_ok:
                        parser.error("expected a package directory or matching metadata file")
                    return report(current, "non_regular")
        except FileNotFoundError:
            if not missing_ok:
                parser.error("target does not exist")
            return False
        except (OSError, ValueError):
            if not missing_ok:
                parser.error("target is inaccessible")
            return report(current, "unreadable")
        return True

    def read(path):
        try:
            with path.open("rb") as stream:
                data = stream.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                return report(path, "too_large")
            return data.decode("utf-8")
        except (OSError, UnicodeError):
            return report(path, "unreadable")

    visited = set()

    def check_skill(path):
        if path in visited:
            return
        visited.add(path)
        if "Agent Skills" not in result["profiles"]:
            result["profiles"].append("Agent Skills")
        text = read(path)
        if text is None:
            return
        header = re.match(r"---[ \t]*\r?\n(.*?)^---[ \t]*\r?$", text, re.M | re.S)
        if not header:
            return report(path, "frontmatter", "issues")
        body = text[header.end():]
        if not body.strip():
            report(path, "body_missing", "issues")
        for index, link in enumerate(resource_links(body)):
            if index >= MAX_ENTRIES:
                report(path, "link_limit")
                break
            if ".." in Path(link).parts or link.endswith("/"):
                report(path, "review_link")
            elif entry(path.parent / link) is False:
                report(path.parent / link, "missing_reference", "issues")
        if yaml is None:
            return report(path, "yaml_unavailable")
        try:
            raw = header[1]
            if any(isinstance(t, yaml.tokens.AliasToken) for t in yaml.scan(raw)):
                return report(path, "yaml_alias")
            fields = yaml.load(raw, Loader=HeaderLoader)
        except DuplicateKey:
            return report(path, "duplicate_key", "issues")
        # Malformed explicit YAML scalar tags may raise native constructor errors.
        except (yaml.YAMLError, ValueError, TypeError, OverflowError, RecursionError,
                LookupError, AttributeError):
            return report(path, "yaml_invalid", "issues")
        if not isinstance(fields, dict):
            return report(path, "frontmatter", "issues")
        result["checked"].append(str(path.relative_to(root))[:120])
        name, desc = fields.get("name"), fields.get("description")
        if not (isinstance(name, str) and 1 <= len(name) <= 64
                and all(c == "-" or c.isalnum() and c.lower() == c for c in name)
                and not name.startswith("-") and not name.endswith("-") and "--" not in name):
            report(path, "name_invalid", "issues")
        elif name != path.parent.resolve().name:
            report(path, "name_mismatch", "issues")
        if not isinstance(desc, str) or not desc.strip() or len(desc) > 1024:
            report(path, "description_invalid", "issues")
        if "compatibility" in fields:
            value = fields["compatibility"]
            if not isinstance(value, str) or not 1 <= len(value) <= 500:
                report(path, "compatibility_invalid", "issues")
        if "metadata" in fields:
            value = fields["metadata"]
            if not isinstance(value, dict) or any(
                    not isinstance(k, str) or not isinstance(v, str) for k, v in value.items()):
                report(path, "metadata_invalid", "issues")

    def read_object(path):
        def invalid_number(value):
            raise ValueError

        text = read(path)
        if text is None:
            return
        try:
            fields = json.loads(text, object_pairs_hook=unique_mapping, parse_constant=invalid_number)
        except DuplicateKey:
            return report(path, "duplicate_key", "issues")
        except (ValueError, RecursionError):
            return report(path, "json_invalid", "issues")
        if not isinstance(fields, dict):
            return report(path, "json_invalid", "issues")
        result["checked"].append(str(path.relative_to(root))[:120])
        return fields

    def portable_components():
        for stem, field in (("mcp", "mcpServers"), ("hooks", "hooks")):
            path = root / (stem + ".json")
            if not entry(path):
                continue
            data = read_object(path)
            if data is not None and (set(data) != {"$schema", field}
                                     or data["$schema"] != SCHEMA_BASE + stem + ".schema.json"
                                     or not isinstance(data[field], dict)):
                report(path, "component_schema", "issues")

    # A package can expose the same Skill through several manifests. Bound the
    # total candidate count and keep a single record of each file inspected.
    # A declared single Skill and a fixed scan of its children can coexist.
    declared_folders = set()
    config_files = set()

    def declared_paths(manifest, fields, keys):
        for key in keys:
            if key not in fields:
                continue
            values = fields[key] if isinstance(fields[key], list) else [fields[key]]
            for value in values[:MAX_ENTRIES]:
                if not isinstance(value, str):
                    report(manifest, "review_" + key)
                    continue
                if not (value.startswith("./") or (key == "skills" and value == ".")) or (
                        ".." in Path(value).parts or "\\" in value or "\x00" in value):
                    report(manifest, "unsafe_or_unsupported_" + key)
                    continue
                path = root / value
                directory = key == "skills"
                present = entry(path, directory=directory)
                if present is False:
                    report(path, "missing_declared_path", "issues")
                elif present:
                    if directory:
                        declared_folders.add(path)
                    elif key != "onboardingSkill":
                        config_files.add(path)
            if len(values) > MAX_ENTRIES:
                report(manifest, "limit")

    def check_plugin():
        default = root / "skills"
        configs = {}
        for filename in MANIFESTS:
            path = root / filename
            if (not explicit or path == source) and entry(path):
                fields = read_object(path)
                if fields is None:
                    continue
                configs[filename] = fields
                if not isinstance(fields.get("name"), str) or not fields["name"].strip():
                    report(path, "plugin_name_invalid", "issues")
        if not any(result[key] for key in ("checked", "issues", "skipped")):
            report(root, "no_manifest")
        portable, codex, claude = (configs.get(key) for key in MANIFESTS)
        if portable is not None:
            schema = portable.get("$schema")
            if schema == SCHEMA_BASE + "plugin.schema.json":
                result["profiles"].append("Agent Plugins 1.1.0")
                name = portable.get("name")
                if not isinstance(name, str) or not re.fullmatch(
                        r"(?!.*(?:--|\.\.))[a-z0-9](?:[a-z0-9.-]{0,62}[a-z0-9])?", name):
                    report(root / "plugin.json", "plugin_name_invalid", "issues")
                if set(portable) - PORTABLE_FIELDS:
                    report(root / "plugin.json", "unknown_manifest_field", "issues")
                portable_components()
            elif schema == "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json":
                result["profiles"].append("Agent Plugins 1.0.0")
                report(root / "plugin.json", "review_version_rules")
            else:
                report(root / "plugin.json", "unknown_schema")

        if codex is not None:
            result["profiles"].append("Codex")
        extensions = (portable or {}).get("extensions")
        overlay = extensions.get("com.openai") if isinstance(extensions, dict) else None
        codex_keys = ("apps", "hooks", "mcpServers", "onboardingSkill")
        if isinstance(overlay, dict):
            declared_paths(root / MANIFESTS[0], overlay, codex_keys)
        elif codex is not None:
            declared_paths(root / MANIFESTS[1], codex, codex_keys + (() if portable is not None else ("skills",)))
        if claude is not None:
            result["profiles"].append("Claude Code")
            declared_paths(root / MANIFESTS[2], claude, ("skills", "hooks", "mcpServers"))
        # Claude's default layout does not require a dedicated manifest.
        if claude is not None or (not explicit and not configs):
            for filename in ("hooks/hooks.json", ".mcp.json"):
                if entry(root / filename):
                    config_files.add(root / filename)
        # Claude adds custom directories. Portable plugins always use skills/.
        scan_default = portable is not None or claude is not None or "skills" not in (codex or {})
        folders = sorted(declared_folders)
        if scan_default and default not in declared_folders and entry(default, directory=True):
            folders.append(default)
        for path in sorted(config_files)[:MAX_ENTRIES]:
            if path.suffix == ".json":
                read_object(path)
            else:
                report(path, "review_config")
        if len(config_files) > MAX_ENTRIES:
            report(root, "limit")
        remaining = MAX_ENTRIES
        for folder in folders:
            if not remaining:
                report(folder, "limit")
                break
            declared = folder in declared_folders
            direct = declared and entry(folder / "SKILL.md")
            if direct:
                check_skill(folder / "SKILL.md")
                remaining -= 1
                if not (scan_default and folder == default):
                    continue
            try:
                with os.scandir(folder) as rows:
                    entries = list(islice(rows, remaining + 1))
                    names = [row.name for row in entries[:remaining] if not row.is_file(follow_symlinks=False)]
                limited = len(entries) > remaining
                if limited:
                    report(folder, "limit")
                remaining -= min(len(entries), remaining)
                found = direct
                for name in sorted(names):
                    path = folder / name / "SKILL.md"
                    if entry(path):
                        found = True
                        check_skill(path)
                if declared and not found and not limited:
                    report(folder, "no_skill_found")
            except OSError:
                report(folder, "unreadable")

    if entry(source, directory=not explicit, missing_ok=False):
        if skill:
            path = root / "SKILL.md"
            present = entry(path)
            if present:
                check_skill(path)
            elif present is False:
                report(path, "missing_skill", "issues")
        else:
            check_plugin()
    print(json.dumps(result))


if __name__ == "__main__":
    main()
