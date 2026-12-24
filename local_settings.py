"""Runs inside the NOCA sandbox: settings that suit a small model on your own computer.

"local" gives the planner and the worker a memory size, a short reply limit and
NOCA's own repair options for models that write tool calls loosely. "cloud"
takes exactly those settings out again.
"""
import re
import sys
import tomllib

LOCAL = ("context_window", "temperature", "repair_json_arguments", "constrained_planner_schema", "max_output_tokens")


def tune(text, mode, window, limit):
    before = tomllib.loads(text)
    want = {"context_window": window, "temperature": 0.0, "repair_json_arguments": True,
            "constrained_planner_schema": True, "max_output_tokens": limit} if mode == "local" else {}
    was_local = any("context_window" in m for m in before.get("models", {}).values())
    if mode != "local" and not was_local:
        return text
    lines, role = [], None
    for line in text.splitlines():
        header = re.fullmatch(r"\s*\[(.+?)\]\s*", line)
        if header:
            found = re.fullmatch(r"models\.([A-Za-z_]+)", header[1])
            role = found[1] if found else None
        elif role and re.match(rf"\s*({'|'.join(LOCAL)})\s*=", line):
            continue
        lines.append(line)
        if header and role:
            lines += [f"{key} = {str(value).lower()}" for key, value in want.items()]
    new = "\n".join(lines) + "\n"
    for model in before.get("models", {}).values():
        for key in LOCAL:
            model.pop(key, None)
        model.update(want)
    if tomllib.loads(new) != before:
        raise ValueError("unexpected change; nothing was saved")
    return new


if __name__ == "__main__":
    path = "/app/config/config.toml"
    with open(path, encoding="utf-8") as handle:
        old = handle.read()
    new = tune(old, sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
    if new != old:
        save(path, new)  # noqa: F821 - from reply_limit.py
    print("ok")
