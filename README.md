# Space Ocean Control Panel for NOCA

A local web page for running [NVIDIA NOCA](https://github.com/NVIDIA/NOCA), the computer-use agent, without typing commands.

**Made by [Space Ocean Corp](https://spaceoceancorp.com). This is not a NOCA or NVIDIA product.** It is an independent add-on that lets you use NVIDIA's NOCA software, which you install separately. NVIDIA does not make, endorse or support it.

<img src="docs/screenshot.png" alt="Space Ocean Control Panel for NOCA showing a finished job with its answer, steps, activity and estimated cost" width="800">

**[How to use it, with example requests](docs/how-to.md)** · **[What to install](#what-to-install)** · **[FAQ](docs/faq.md)**

## What it does

- Starts NOCA's gateway and model router, and checks that every part is working.
- Runs jobs one after another from a queue.
- Shows each action NOCA wants approved, in plain words, with **Allow** and **Don't allow** buttons.
- Auto-approves browser and desktop actions. This is on by default, and you can turn it off at any time, even in the middle of a job. NOCA's terminal tool still asks unless you allow that too, but a desktop click can open a terminal window, so this is not a barrier. See [Safety](#safety).
- Pauses a job when its estimated cost reaches a limit you set.
- Fills in example requests for common jobs.
- Shows NOCA's screen live, so you can click and type on it yourself.
- Works offline with an AI model you have already downloaded, through Ollama, LM Studio, llama.cpp or a similar program.
- Shuts everything down with one button.
- Shows each startup step while NOCA starts.
- Can save your API key, so you don't enter it each time.
- Opens NOCA's browser at full size, and lets you zoom in on the live screen.
- Lets you choose the online model in **Settings**. If you don't choose, it uses Claude Opus 5.5.
- Shows the steps, activity, screenshots and answer while a job runs.
- Pauses, resumes or stops a job, takes new instructions while it runs, and runs follow-ups when it has finished.
- Cuts the cost of longer jobs with Claude, by asking it to remember what it has already read. See [Time and cost](#time-and-cost).
- Gets NOCA ready as soon as the page opens, and shows what NOCA does as it happens.
- Counts tokens and estimates the cost at list prices.
- Saves requests you use often, sends notifications, saves a report of any job, and deletes past jobs from your list.

It uses only the Python standard library, so it needs no extra Python packages. NOCA itself needs [more software](#what-to-install).

## Time and cost

**Cost:** NOCA sends the whole job so far to the model again at every step. Claude can remember that part and charge a twentieth of the normal price for it with the default model, but only when asked, and NOCA v0.0.2 never asks. This app does. A real web research job with 14 model requests cost $0.57 with Claude Opus 5.5, and would have cost $1.26 without this. Short jobs save less, and a job of one or two steps saves almost nothing. The page shows what each job saved.

**Speed:** the page opens at once and NOCA starts by itself. With NOCA's desktop already on, it is ready a few seconds after you press **Start**. NOCA then checks its sandbox before each job, which takes about 15 seconds.

Our own small jobs took from under 30 seconds to about 90 seconds and cost about $0.08 to $0.51 with Claude Opus 5.5. A website check costs more. See [what to expect](docs/how-to.md#how-long-it-takes-and-what-it-costs), with a comparison to monthly plans.

## What to install

### On any computer

| Software | What it is for |
|---|---|
| [NOCA v0.0.2](https://github.com/NVIDIA/NOCA), from NVIDIA | The agent that does the work |
| This app: press **Code** above, then **Download ZIP**, or clone it | The control panel |
| Docker: [Engine](https://docs.docker.com/engine/install/) on Linux or in WSL2, [Colima](https://github.com/abiosoft/colima) on Mac | Runs NOCA's agent in a sandbox |
| [Cosign](https://docs.sigstore.dev/cosign/system_config/installation/) | Lets NOCA check that its downloads are genuine |
| [Python 3.11 or newer](https://www.python.org/downloads/) | Runs this app |
| An Ubuntu desktop, usually a virtual machine made with [Multipass](https://canonical.com/multipass/install) | The separate computer NOCA controls |

On Linux and WSL2, NOCA also needs `lsof`, `curl`, `tar` and `sha256sum`.

### Extra for your system

- **Windows:** [WSL2 with Ubuntu](https://learn.microsoft.com/windows/wsl/install). NOCA, Cosign and Python go inside Ubuntu. Multipass goes on Windows itself. You can use any other Ubuntu desktop that NOCA can reach over SSH.
- **Mac:** [Homebrew](https://brew.sh), which installs Docker, Colima, Cosign and Multipass.
- **Linux:** nothing more.

We have only tested this app on Windows with WSL2.

**Using Docker Desktop with WSL2?** The NOCA v0.0.2 sandbox does not start there without a patch. [NVIDIA/NOCA#121](https://github.com/NVIDIA/NOCA/issues/121) has the cause and the patch.

### The AI: choose one

- **Online:** an API key, such as one from [Anthropic](https://platform.claude.com) for Claude. It is billed per job.
- **Offline:** [Ollama](https://ollama.com/download), [LM Studio](https://lmstudio.ai) or [llama.cpp](https://github.com/ggml-org/llama.cpp), and a downloaded model that can use tools. Desktop jobs also need a model that can see pictures.

### Set it up in this order

1. Install the software above.
2. Follow NVIDIA's quickstart, linked from the [NOCA page](https://github.com/NVIDIA/NOCA), until you have a gateway, a sandbox and a virtual machine linked to it. It uses terminal commands.
3. Add model routes for `noca/planning` and `noca/general`, which the quickstart also covers.
4. Run this app.

## Run it

```bash
python3 server.py
```

The page opens at `http://localhost:8791`. Paste your API key and press **Start**. Press **Shut down** on the page to quit.

On Windows, make a shortcut to this, using your own distribution name and path. It opens only the app's page, without a terminal window:

```text
"C:\Program Files\WSL\wslg.exe" -d Ubuntu -- python3 "/path/to/noca-control-panel/server.py" --no-terminal
```

With `--no-terminal`, the app writes its messages to `~/.local/state/noca-control-panel/messages.txt` instead.

## Settings

The app finds your sandbox and virtual machine by itself. To change something, copy `config.example.json` to `config.json` and keep only the lines you need.

| Setting | Meaning | Default |
|---|---|---|
| `noca` | Path to the NOCA program | `noca` on your `PATH`, then `~/.local/bin/noca` |
| `sandbox` | Which sandbox to use | A ready one linked to a virtual machine |
| `port` | Port for this page | 8791 |
| `router_port` | Port of NOCA's model router | 8090 |
| `reply_limit` | Longest reply, in tokens, for Claude models | 16000 |
| `local_port` | Port the app uses to reach a model on this computer | 8792 |
| `saver_port` | Port the app uses to make Claude cheaper. 0 turns this off | 8793 |
| `multipass_vm` | Multipass machine to start when the desktop is off | None |

## Safety

- **Your API key:** the app passes it to NOCA's router and never logs it. It saves the key only if you turn on **Save my API key**. On Windows with WSL, the saved key is encrypted with your Windows account. On other systems it is an unencrypted file that only your user account can open. Either way, programs running under your account could read it. Turning the switch off deletes it. For Anthropic, it first checks the key with a free request.
- **Local only:** the page listens on `127.0.0.1` and refuses requests from other sites.
- **Savings:** while the app is open, NOCA's requests to Claude pass through the app on their way to Anthropic. It adds the "remember this" mark and sends them to `api.anthropic.com` and nowhere else. Your key and the requests pass through in memory and are never written down.
- **Starting by itself:** with a saved key, the app connects NOCA to your model as soon as the page opens. No job starts until you press **Run**, so this costs nothing. Turn off **Get NOCA ready when this app opens** in **Settings** to start it yourself.
- **Your data:** do not type passwords, codes, card numbers or private information. Everything you type, and NOCA's screenshots, go to your model provider unless offline mode is on, and copies are kept. See [where your information goes](docs/faq.md#what-leaves-my-computer). Keep private files off that machine.
- **Approvals:** NOCA decides which actions need approval. **Auto-approve browser and desktop actions** is on by default and answers those for you. Untick it to approve each one yourself; your choice is remembered. It can click, type and submit forms without asking, so say in your request what it must not do. NOCA's terminal tool has its own box, which clears after each job.
- **Auto-approve can reach the terminal:** with it on, NOCA could open a terminal window on its desktop and type commands there without asking, for example if a web page misleads it. The separate terminal box does not prevent this. Untick auto-approve for websites you don't trust, and give NOCA a machine and an account that hold nothing you need to protect.
- **When auto-approve stops by itself:** if NOCA can't tell whether an action worked, it asks you what happened. After that it asks about every action for the rest of that job, and auto-approve can't be turned back on for it.
- **Live screen:** what you type there goes to NOCA's desktop, not to the model. NOCA's later screenshots can still show it.
- **Offline mode:** only accepts model programs on this computer. Websites still see what NOCA does on them.
- **Cost limit:** this is an estimate, checked every few seconds while the app is open. A job can go a little over it. Set a spending limit with your provider too.
- **Closing the page:** about 30 seconds later, the app stops unfinished jobs, deletes their screenshots, clears the job list and quits. NOCA keeps its own text record. Your key stays connected until you press **Shut down**. A saved key stays saved.

## What it changes in NOCA

For Claude models, the app adds `max_output_tokens` to the sandbox's `/app/config/config.toml`. NOCA v0.0.2 leaves that value out and Anthropic rejects the request without it ([NVIDIA/NOCA#125](https://github.com/NVIDIA/NOCA/issues/125)). It does not change limits that are already set, or other providers.

With **Auto-approve browser and desktop actions** on, the app edits `executor.py` inside the sandbox, so NOCA skips the question for that job. NOCA's own reset still applies: once it can't tell whether an action worked, it asks about every action again. Without this change, each approval restarts NOCA's worker, and a click can expire before it runs. The permission is renewed while the app is open and runs out after three minutes. NOCA's terminal and file transfer tools still ask.

To make Claude cheaper, the app adds a `panel-saver` provider to NOCA's router and points `noca/planning` and `noca/general` at it while the app is open. It points them back when it closes. If the app is cut off, for example by a power cut, [the FAQ](docs/faq.md#noca-says-it-cant-reach-the-model) says how to put them back. This is only used when NOCA talks straight to Anthropic.

To start jobs sooner, the app adds a small file, `_panel_quick.py`, to NOCA's agent in the sandbox and two lines to its `__main__.py`. NOCA's small questions, such as "is another job running?", then skip loading its AI libraries. NOCA's own code still answers them, its security checks are unchanged, and only NOCA v0.0.2 is touched. The app also reads the job records in the sandbox directly, without changing them.

In offline mode, the app adds a `panel-local` provider to NOCA's router, points `noca/planning` and `noca/general` at it, and adds settings for smaller models to `config.toml`. Going back to the online model restores the routes and removes those settings. With Ollama, it also makes a copy of the model's settings named `noca-...`, which shares the original's files.

## Tests

```bash
python3 -m unittest discover tests
```

The tests use a stand-in for NOCA, so they need no key and cost nothing.

Tested for real only on Windows 11 with WSL2, Docker Desktop, a Multipass virtual machine and Claude. Other setups should work but have not been tried.

## License

The code is under the [Apache License 2.0](LICENSE). That license does not cover the Space Ocean name or logo, so replace them if you publish your own version. NOCA and NVIDIA are names of NVIDIA's, used here only to say what this works with.
