<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/space-ocean-white.png">
  <img src="assets/space-ocean-black.png" alt="Space Ocean" width="260">
</picture>

# NOCA Control Panel

A local web page for running [NVIDIA NOCA](https://github.com/NVIDIA/NOCA), the computer-use agent, without typing commands.

Made by Space Ocean. This is not an NVIDIA product and NVIDIA does not endorse it.

<img src="docs/screenshot.png" alt="NOCA Control Panel showing a finished job with its answer, steps, activity and estimated cost" width="800">

**[How to use it, with example requests](docs/how-to.md)** · **[FAQ](docs/faq.md)**

## What it does

- Starts NOCA's gateway and model router, and checks that every part is working.
- Runs jobs one after another from a queue.
- Shows each action NOCA wants approved, with **Allow** and **Don't allow** buttons.
- Shows the steps, activity, screenshots and answer while a job runs.
- Pauses, resumes, stops or corrects a running job.
- Counts tokens and estimates the cost at list prices.
- Saves requests you use often, sends notifications, saves a report of any job, and deletes past jobs from your list.

It uses only the Python standard library, so there is nothing else to install.

## Before you start

You need:

- NOCA v0.0.2 with a gateway, a sandbox and a registered virtual machine linked to it. Follow [NVIDIA's quickstart](https://github.com/NVIDIA/NOCA) first.
- Model routes for `noca/planning` and `noca/general`, and an API key for that provider.
- Python 3.11 or newer on the machine where NOCA runs (Linux, macOS or WSL).

Using Docker Desktop with WSL2? The NOCA v0.0.2 sandbox does not start there. [NVIDIA/NOCA#121](https://github.com/NVIDIA/NOCA/issues/121) has the cause and a patch.

## Run it

```bash
python3 server.py
```

The page opens at `http://localhost:8791`. Paste your API key and press **Start**. Close the terminal window to quit.

On Windows, make a shortcut to this, using your own distribution name and path:

```text
wsl.exe -d Ubuntu --exec python3 /path/to/noca-control-panel/server.py
```

## Settings

The app finds your sandbox and virtual machine by itself. To change something, copy `config.example.json` to `config.json` and keep only the lines you need.

| Setting | Meaning | Default |
|---|---|---|
| `noca` | Path to the NOCA program | `noca` on your `PATH`, then `~/.local/bin/noca` |
| `sandbox` | Which sandbox to use | A ready one linked to a virtual machine |
| `port` | Port for this page | 8791 |
| `router_port` | Port of NOCA's model router | 8090 |
| `reply_limit` | Longest reply, in tokens, for Claude models | 16000 |
| `multipass_vm` | Multipass machine to start when the desktop is off | None |

## Safety

- **Your API key:** the app passes it to NOCA's router and never saves or logs it. For Anthropic, it first checks the key with a free request.
- **Local only:** the page listens on `127.0.0.1` and refuses requests from other sites.
- **Your data:** NOCA sends screenshots of its virtual machine to your model provider. Keep private files off that machine.
- **Approvals:** NOCA decides which actions need approval. Ticking "Don't ask me to approve actions" turns those questions off for that job.
- **Queue:** waiting jobs are kept in memory, so closing the app drops them. A job that has already started keeps running in NOCA.

## What it changes in NOCA

For Claude models, the app adds `max_output_tokens` to the sandbox's `/app/config/config.toml`. NOCA v0.0.2 leaves that value out and Anthropic rejects the request without it ([NVIDIA/NOCA#125](https://github.com/NVIDIA/NOCA/issues/125)). It does not change limits that are already set, or other providers.

## Tests

```bash
python3 -m unittest discover tests
```

The tests use a stand-in for NOCA, so they need no key and cost nothing.

Tested for real only on Windows 11 with WSL2, Docker Desktop, a Multipass virtual machine and Claude. Other setups should work but have not been tried.

## License

The code is under the [Apache License 2.0](LICENSE). The Space Ocean name and logo are not covered by that license.
