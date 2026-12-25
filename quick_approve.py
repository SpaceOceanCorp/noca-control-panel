"""Runs as root inside the NOCA sandbox: lets auto-approved clicks happen at once.

NOCA 0.0.2 stops and restarts its worker for every approval. A desktop click is
tied to a screenshot that expires after 30 seconds, so on a busy computer an
approved click is often too late, is thrown away, and is asked for again.

This teaches NOCA's approval step to skip the question for browser and desktop
tools, for one job, while the panel keeps saying so. The terminal tool and file
transfers are never covered. The marks are owned by root, so the agent cannot
create them, and they lapse by themselves when the panel closes.

When NOCA cannot tell what an action did, it cancels every approval given in
advance: from then on it uses needs_approval itself as the rule. The skip stands
aside then, so NOCA asks about every action again, as it does without the panel.
"""
import os
import re
import sys
import time

MARKS = "/usr/local/lib/noca-panel-auto"
LASTS = 180  # seconds a mark stays valid; the panel renews it while it is open
START = "def needs_approval(tool: str, args: dict) -> bool:\n"
RULE = "            required = self.approval_required(call.tool_name, deepcopy(args))\n"
SKIP = RULE + '''            if required is True and self.approval_required is not needs_approval \\
                    and _panel_auto_approved(call.tool_name):  # added by NOCA Control Panel
                required = False
'''
# The first version of this app changed needs_approval itself, so its skip also outlived NOCA's reset.
OLD_END = '    return tool == "browser" or not read_only_call(tool, args)\n'
OLD_CHECK = f'''    if _panel_auto_approved(tool):  # added by NOCA Control Panel
        return False
{OLD_END}'''
HELPER = f'''def _panel_auto_approved(tool: str) -> bool:
    """Added by NOCA Control Panel: the person chose auto-approve for this job."""
    import os, re, sys, time
    if tool not in ("browser", "computer", "computer_action", "accessibility"):
        return False
    try:
        words = sys.argv
        task = next((w.split("=", 1)[1] for w in words if w.startswith("--task-id=")), None) \\
            or words[words.index("--task-id") + 1]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{{0,127}}", task):
            return False
        mark = os.stat(os.path.join("{MARKS}", task))
        return mark.st_uid == 0 and -5 <= time.time() - mark.st_mtime < {LASTS}
    except (OSError, ValueError, IndexError):
        return False


'''


def patched(text):
    """The new source, or None when this is not the version of NOCA we know."""
    text = text.replace(HELPER, "").replace(OLD_CHECK, OLD_END).replace(SKIP, RULE)
    if "_panel_auto_approved" in text or text.count(START) != 1 or text.count(RULE) != 1:
        return None
    text = text.replace(START, HELPER + START).replace(RULE, SKIP)
    compile(text, "executor.py", "exec")
    return text


def install(path):
    with open(path, encoding="utf-8") as handle:
        old = handle.read()
    new = patched(old)
    if new is None:
        return False
    if new == old:
        return True
    info = os.stat(path)
    with open(path + ".panel", "w", encoding="utf-8") as handle:
        handle.write(new)
    os.chmod(path + ".panel", info.st_mode & 0o777)
    os.replace(path + ".panel", path)
    return True


def main(action, task):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", task):
        raise SystemExit("bad task id")
    mark = os.path.join(MARKS, task)
    if action == "off":
        if os.path.exists(mark):
            os.remove(mark)
        return "off"
    import importlib.util
    folder = importlib.util.find_spec("noca_agent").submodule_search_locations[0]
    if not install(os.path.join(folder, "executor.py")):
        return "unsupported"
    os.makedirs(MARKS, mode=0o755, exist_ok=True)
    for name in os.listdir(MARKS):  # tidy up marks that lapsed long ago
        if time.time() - os.stat(os.path.join(MARKS, name)).st_mtime > 86400:
            os.remove(os.path.join(MARKS, name))
    with open(mark, "w", encoding="utf-8"):
        pass
    os.utime(mark)
    return "on"


if __name__ == "__main__":
    print(main(sys.argv[1], sys.argv[2]))
