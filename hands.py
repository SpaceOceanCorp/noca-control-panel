"""Runs inside the NOCA sandbox: the live screen, and your own mouse and keyboard.

It reads one JSON request per line and answers with one JSON line. It uses the
same client as NOCA's agent, so the desktop's credentials never leave the
sandbox. Nothing typed here is logged or sent to a model.
"""
import asyncio
import json
import sys
from pathlib import Path


def action(ask):
    """Turn one request from the page into one NOCA action, and say if it needs the focused window."""
    kind = ask["do"]
    if kind in ("click", "scroll"):
        target = {"point": {"space": "capture_px", "x": int(ask["x"]), "y": int(ask["y"])}}
        if kind == "click":
            return {"action": "click", "target": target, "button": ask["button"], "count": ask["count"]}, False
        return {"action": "scroll", "target": target, "direction": ask["direction"], "amount": ask["amount"]}, False
    if kind == "type":
        return {"action": "type_text", "target": {"focused": True}, "text": ask["text"]}, True
    if kind == "keys":
        return {"action": "hotkey", "target": {"focused": True}, "keys": ask["keys"]}, True
    raise ValueError("unknown request")


# Makes NOCA's browser fill its desktop. Harmless where wmctrl is missing or the window is already full size.
FILL = ("for w in $(wmctrl -lx | awk 'tolower($3) ~ /chrom/ {print $1}'); do "
        "wmctrl -i -r $w -b add,maximized_vert,maximized_horz; done")


async def answer(client, ask):
    if ask["do"] == "fill":
        await client.request("terminal", "POST", "/command/execute", mutating=True, data={"command": FILL, "timeout": 10})
        return {"ok": True}

    if ask["do"] == "shell":
        # Used only by the panel's own self-test to set up and read its throwaway scaffolding on the
        # target. Not reachable from the web API (post_desk never sends "shell").
        res = await client.request("terminal", "POST", "/command/execute", mutating=True,
                                   data={"command": ask["cmd"], "timeout": min(int(ask.get("timeout", 20)), 40)})
        data = res.get("data", res)
        return {"out": (data.get("output") or "") + (data.get("error") or ""), "rc": data.get("return_code")}

    async def shot(**where):
        got = await client.request("computer", "GET", "/screenshot/", params={"media_type": "image/jpeg", **where})
        return got["data"]["state"]

    if ask["do"] != "look":
        step, focused = action(ask)
        where = {}
        if focused:
            roots = (await client.request("computer", "GET", "/accessibility/windows",
                                          params={"limit": 100}))["data"]["roots"]
            root = next((r for r in roots if r.get("focused") and "visual_action" in r.get("capabilities", [])), None)
            if not root:
                return {"error": "Click where you want to type first."}
            where = {"root_id": root["root_id"]}
        state = await shot(**where)
        done = await client.request("computer", "POST", "/actions", mutating=True, data={
            "state_id": state["header"]["state_id"], "actions": [step], "deadline_ms": 15000})
        if "debug" in ask:
            return {"debug": done["data"]}
        await asyncio.sleep(0.3)
    state = await shot()
    size = state["geometry"]
    return {"image": state["image"]["base64"], "width": size["image_width_px"], "height": size["image_height_px"]}


async def main():
    from noca_agent.clients import ServiceClients, ServiceError
    from noca_agent.config import load_settings
    settings = load_settings(Path("/app/config/config.toml"), state_dir=Path("/app/.noca_runs"))
    loop = asyncio.get_running_loop()
    async with ServiceClients(settings) as client:
        print(json.dumps({"ready": True}), flush=True)
        while line := await loop.run_in_executor(None, sys.stdin.readline):
            try:
                reply = await answer(client, json.loads(line))
            except ServiceError as error:
                reply = {"error": f"NOCA's desktop did not accept that ({error.code}). Try again."}
            except Exception as error:
                reply = {"error": f"That did not work ({type(error).__name__}). Try again."}
            print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
