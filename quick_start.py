"""Runs as root inside the NOCA sandbox: makes NOCA's own small commands answer at once.

Before every job NOCA 0.0.2 asks its agent a few small questions, such as "is
another job running?". Each one loads all of its AI libraries first, about three
seconds a time, although the answer only comes from a small database.

This lets those questions skip the libraries. NOCA's own code still answers
them. Running a job is not changed at all. Only the version of NOCA this was
tested with is touched, and "off" puts the original back.
"""
import hashlib
import importlib.util
import os
import sys

# NOCA 0.0.2, the only version this knows.
KNOWN = {"cli.py": "4df06d7efffe5e71b1b8437168f54dfb03ddb2f43ad7706f42b6c462b9b8c443",
         "store.py": "26ee8cfa45cd6cbccf568210c9c1f4a772a89a6a87b6dae3298a70ea39b4b155"}
CALL = "from noca_agent.cli import main\n"
QUICK = "from noca_agent import _panel_quick  # added by NOCA Control Panel\n\n_panel_quick.prepare()\n"
HELPER = '''"""Added by NOCA Control Panel. Small questions about saved jobs do not need NOCA's AI libraries."""
import json
import sys
import types

QUESTIONS = ("list", "status", "events", "respond")


def command(words):
    """The first word that is not an option or an option's value."""
    skip = False
    for word in words:
        if skip:
            skip = False
        elif word.startswith("--"):
            skip = "=" not in word
        else:
            return word
    return None


class Plain:
    archives = ()

    def __init__(self, **values):
        self.__dict__.update(values)

    @classmethod
    def model_validate(cls, value):
        return value


def prepare():
    if command(sys.argv[1:]) not in QUESTIONS:
        return
    library, messages = types.ModuleType("pydantic_ai"), types.ModuleType("pydantic_ai.messages")
    executor = types.ModuleType("noca_agent.executor")
    library.RunUsage, library.messages = dict, messages
    messages.ModelMessagesTypeAdapter = types.SimpleNamespace(validate_json=json.loads)
    executor.ExecutionResult = executor.HumanRequest = executor.Observation = executor.StepOutput = Plain
    sys.modules.update({"pydantic_ai": library, "pydantic_ai.messages": messages, "noca_agent.executor": executor})
'''


def replace(path, text):
    with open(path + ".panel", "w", encoding="utf-8") as handle:
        handle.write(text)
    os.chmod(path + ".panel", 0o644)
    os.replace(path + ".panel", path)


def main(action, folder=None):
    folder = folder or importlib.util.find_spec("noca_agent").submodule_search_locations[0]
    start, helper = os.path.join(folder, "__main__.py"), os.path.join(folder, "_panel_quick.py")
    with open(start, encoding="utf-8") as handle:
        now = handle.read()
    plain = now.replace(QUICK, "")
    if action == "on":
        for name, known in KNOWN.items():
            with open(os.path.join(folder, name), "rb") as handle:
                if hashlib.sha256(handle.read()).hexdigest() != known:
                    action = "unsupported"
        if plain.count(CALL) != 1:
            action = "unsupported"
    wanted = plain.replace(CALL, QUICK + CALL) if action == "on" else plain
    if action == "on":
        replace(helper, HELPER)
    if wanted != now:
        replace(start, wanted)
    if action != "on" and os.path.exists(helper):
        os.remove(helper)
    return action


if __name__ == "__main__":
    print(main(sys.argv[1]))
