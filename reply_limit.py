"""Runs inside the NOCA sandbox: give each Claude role a reply limit.

Anthropic requires max_tokens and NOCA 0.0.2 leaves it out, so every job
fails with error 400 without this (NVIDIA/NOCA#125). Other providers are left
alone. Safe to run again: it changes nothing when the limit is already there.
"""
import os
import re
import sys
import tempfile
import tomllib


def add_limit(text, limit):
    """Return the config text with a limit on each Claude role that lacks one."""
    before = tomllib.loads(text)
    roles = [role for role, model in before.get("models", {}).items()
             if str(model.get("profile_model", "")).startswith("anthropic:")
             and "max_output_tokens" not in model]
    for role in roles:
        text = re.sub(rf"(?m)^\[models\.{re.escape(role)}\][ \t]*$",
                      lambda m: f"{m[0]}\nmax_output_tokens = {limit}", text, count=1)
        before["models"][role]["max_output_tokens"] = limit
    if tomllib.loads(text) != before:
        raise ValueError("unexpected change; nothing was saved")
    return text


def main(path, limit):
    with open(path, encoding="utf-8") as handle:
        old = handle.read()
    new = add_limit(old, limit)
    if new == old:
        return "already set"
    save(path, new)
    return "set"


def save(path, text):
    info = os.stat(path)
    fd, temporary = tempfile.mkstemp(dir=os.path.dirname(path))
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.chmod(temporary, info.st_mode & 0o777)
    if os.geteuid() == 0:
        os.chown(temporary, info.st_uid, info.st_gid)
    os.replace(temporary, path)


if __name__ == "__main__":
    print(main("/app/config/config.toml", int(sys.argv[1])))
