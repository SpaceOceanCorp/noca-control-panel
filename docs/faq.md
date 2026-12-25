# Frequently asked questions

For step-by-step help and example requests, see [How to use Space Ocean Control Panel for NOCA](how-to.md).

## The basics

### What is NOCA?

[NOCA](https://github.com/NVIDIA/NOCA) is NVIDIA's open source computer-use agent. It looks at a screen, decides what to do, then clicks, types or runs commands.

### What is Space Ocean Control Panel for NOCA?

A local web page for running NOCA without typing commands. Space Ocean Corp makes it. It is an independent add-on for NVIDIA's NOCA software, not a NOCA or NVIDIA product, and NVIDIA does not make, endorse or support it.

### Is it a chatbot?

No. A chatbot answers questions. NOCA does tasks on a computer. For a quick question, a chatbot is faster and cheaper.

### What software do I need?

NOCA, Docker, Cosign, Python 3.11 or newer, and an Ubuntu desktop for NOCA to control. Windows also needs WSL2. See [the full list, with links](../README.md#what-to-install).

### Which AI does the thinking?

The one you choose under **Online model** in **Settings**. If you don't choose, NOCA uses the model it was set up with, or Claude Opus 5.5 if it has none.

Claude Opus 5.5 is the only online model we have tested. The others in the list may behave differently, so try a small job first. Pick **Another model** to type a name yourself. The app can't estimate costs, or pause at your cost limit, for a model it has no price for.

You can't change models while a job is active. To use a model on your own computer instead, press **Offline**.

### Can I just open the HTML file?

No. The page needs `server.py` running behind it. Run `python3 server.py` and the page opens by itself.

## Cost

### Is the app free?

Yes, the app and NOCA are free. Your model provider charges you for each job.

### What does a job cost?

Our small test jobs cost about $0.08 to $0.51 with Claude Opus 5.5 at December 2026 prices. A longer one, which read three web pages and ran a search, cost $0.57. It would have cost $1.26 without the app's savings. See [how long it takes and what it costs](how-to.md#how-long-it-takes-and-what-it-costs). The app shows an estimate for models it has prices for, and your provider's bill is the real figure.

### How does the app make jobs cheaper?

At every step, NOCA sends the whole job so far to the model again. Claude can remember that part and charge a twentieth of the normal price for it with the default model, but only when asked. NOCA v0.0.2 never asks, so the app adds that mark to each request as it passes through. Nothing else about the request changes.

It works by itself with Claude and an Anthropic key. Other providers and offline models are not affected. To turn it off, set `saver_port` to `0` in `config.json`.

### Is it cheaper than a monthly plan?

Only if you run a few jobs. At $0.17 to $0.51 a job, a $20 monthly plan costs the same as about 40 to 120 small jobs. For everyday questions and writing, a plan is usually the better value.

### Can I set a spending limit?

Yes, for each job. Fill in **Pause the job at about $**. The app must stay open for this to work, it only knows the prices of some models, and a job can go a little over. Your provider's own spending limit is the safer backstop.

### Does a Claude subscription cover it?

Not directly. NOCA uses an API key, which is billed separately. Some Claude plans include monthly API credits, so check [Claude's pricing page](https://claude.com/pricing).

## Privacy and safety

### Is my API key saved?

Only if you turn on **Save my API key** in **Settings**. It is off to begin with, so you enter the key again after you shut down.

On Windows with WSL, the saved key is encrypted with your Windows account. On Mac and Linux, it is an unencrypted file that only your user account can open. Programs running under your account could still use it, so leave this off on a shared account. Turning the switch off deletes the saved key straight away.

The page never shows the key. The key box always looks empty, even when a key is in use. **Model connection: on** in Settings means NOCA is connected.

### Can NOCA see my own files or screen?

It works on the virtual machine you linked to it, not on your main desktop. It can see whatever is on that machine, including any folder you share with it, so keep private files off it.

### What leaves my computer?

Everything a job uses, so choose what you type with care:

| Where it goes | What it gets |
|---|---|
| Your model provider, such as Anthropic (not in offline mode) | Your requests, corrections and answers, NOCA's screenshots and the output of its commands. It may keep copies under its own rules |
| Websites the job visits | Anything NOCA types into them |

Copies also stay on your computer:

| Where it is kept | What is kept |
|---|---|
| NOCA's sandbox | A text record of every job. Deleting a job in the app removes its screenshots, not this record |
| The app's browser storage | Requests you save |
| Your downloads folder | Reports you save |

### Can I turn off sending information to the model provider?

Yes, with offline mode. It uses an AI model you have already downloaded, so your requests and the screenshots stay on your computer. Smaller models make more mistakes, and websites still see what NOCA does on them. See [how to work offline](how-to.md#work-offline-with-your-own-model).

### Can I give it a password or other sensitive information?

No. Do not type passwords, one-time codes, API keys, card numbers or private information into a request, a correction or an answer. It would go to your model provider, and copies would be kept in the places listed above. Your model key belongs only in **Settings**.

To use a website that needs a sign-in, [sign in yourself on the live screen](how-to.md#sign-in-to-a-website-yourself).

### Will it ask before doing things?

NOCA decides which actions need approval, and the app shows them with **Allow** and **Don't allow** buttons. It does not ask about everything.

### What does auto-approve do?

- **Auto-approve browser and desktop actions:** the app says yes to those for you. This is on by default. Untick it if you want to approve each action yourself, and the app will remember. NOCA's terminal tool still asks. You can switch this on or off in the middle of a job.
- **Auto-approve terminal commands too:** NOCA does almost everything without asking. You choose this before the job starts, and it can't be switched off afterwards except with **Stop job**.

Auto-approve includes clicking and typing, so NOCA could submit a form. Say in your request what it must not do. A desktop action could also open a terminal window and type commands there, even with the terminal box unticked, so use auto-approve only for jobs and websites you trust. NOCA's ordinary questions still wait for you.

### Why did auto-approve turn itself off?

NOCA could not tell whether an action worked, for example because the connection dropped in the middle of a click. It asks you what happened, then asks about every action for the rest of that job, so nothing is done twice by mistake. You can't turn auto-approve back on for that job. To use it again, stop the job and start a new one.

### Can other people on my network open the page?

No. It only accepts connections from your own computer.

## Problems

### NOCA says it can't reach the model

If the app was cut off before it could close properly, for example by a power cut, NOCA may still be sending its requests to the app. Open the app again and it repairs this by itself. To use NOCA without the app, run these in the terminal where you use NOCA. If your provider has another name, use that instead of `anthropic`:

```bash
noca router route update noca/planning --provider anthropic
```

```bash
noca router route update noca/general --provider anthropic
```

### Auto-approve is slow, or stopped

The app must stay open. Closing the page stops the job.

### Which models work offline?

Any model that can use tools and runs in Ollama, LM Studio, llama.cpp or a program with an OpenAI-style address on this computer. We have only tried Llama 3.1 8B with Ollama. It connects and uses tools, and it planned two of three small test jobs. We have not run a complete job with it yet, so treat offline mode as experimental. Gemma 3 cannot use tools, so it does not work with NOCA. The app does not download models.

### NOCA's browser says "Chromium didn't shut down correctly"

NOCA's desktop was stopped while its browser was open. Close the message with its x. Pressing **Shut down** closes the browser properly, so the message should not come back.

### It says "Recovery required"

An action failed or was cut off, and NOCA doesn't know whether it took effect. Press **Use a safe answer**, read it in the box on the left, then press **Send answer**.

### Websites do not open, or it says "Could not resolve host"

NOCA's desktop can't look up website names. On an Ubuntu virtual machine, run this inside it:

```bash
sudo mkdir -p /etc/systemd/resolved.conf.d
printf '[Resolve]\nDNS=1.1.1.1 8.8.8.8\nDomains=~.\n' | sudo tee /etc/systemd/resolved.conf.d/dns.conf
sudo systemctl restart systemd-resolved
```

This sends lookups to Cloudflare and Google. To undo it, delete `dns.conf` and restart the service again.

### The page is missing buttons or the key box

An older copy of the app is still running. Close the app's window, wait about 30 seconds for it to stop, then open it again. If you started it in a terminal window, close that too.

### Nothing opens when I click the shortcut

The shortcut runs without a terminal window, so you don't see its messages. Look in `~/.local/state/noca-control-panel/messages.txt` in Ubuntu, or run `python3 server.py` in a terminal to see them as they happen.

### The live screen is half black

NOCA's browser is not filling its desktop. The app makes it full size when NOCA starts and before each job. You can also press the middle button at the top right of the browser window on the live screen.

### It says "Paste the new API key first"

You pressed **Start** or **Replace key** with an empty box. If the top of the page says **Ready**, your key is already working and you can ignore the message.

### My job failed with error 400

Your provider refused the request. Check that your API credit has not run out. With Claude, NOCA v0.0.2 also leaves out a required setting ([NVIDIA/NOCA#125](https://github.com/NVIDIA/NOCA/issues/125)). The app adds it before each job.

### The NOCA desktop can't be reached

Check that its virtual machine is running, then press **Start**.

If this happens on Windows after a restart, the connection between WSL and the virtual machine may be broken. It affects you if WSL reaches the virtual machine through Windows port rules. To see whether you have any, run this in PowerShell on Windows, not in Ubuntu:

```powershell
netsh interface portproxy show all
```

Windows can set those rules up before WSL's network exists, so they are listed but do not work. To repair them, right-click **Start**, open **Terminal (Admin)** or **PowerShell (Admin)**, and run:

```powershell
Restart-Service iphlpsvc
```

Then press **Start** in the app again.

**To repair it automatically,** use the scripts in [relay-repair](../relay-repair). They add a Windows task that runs when you sign in and when a virtual network connects. It restarts that one service, and only if a port rule is not working. The task runs with full Windows rights, so read the scripts first. They are new: we have tested them on one computer, but not yet through a real restart.

Copy the `relay-repair` folder to your Windows drive, open PowerShell as administrator in that folder, and run:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

To remove it:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Remove
```

### The sandbox will not start on Windows

NOCA v0.0.2 has a bug with WSL2 and Docker Desktop. [NVIDIA/NOCA#121](https://github.com/NVIDIA/NOCA/issues/121) has the cause and a patch.

### My job seems stuck

A moving bar means NOCA is working, and the line under it says how long ago something last changed. No bar means it is paused, finished or waiting for you.

Look for a question waiting for your answer. If there is none, check **Activity** for the last thing it did. You can tell NOCA something new, or stop the job.

### I closed the app. What happened to my jobs?

They are gone from the list. About 30 seconds after the page closes, the app stops unfinished jobs, drops the queue, deletes the screenshots and quits. The page warns you first if a job is unfinished. Reloading the page keeps your jobs. Use **Save report** for any answer you want to keep. Jobs you started outside the app keep running.

### Can I delete old jobs?

Yes, for finished, failed and stopped jobs. Closing the page also clears them all.

- **Some:** tick the box beside each one, then press **Delete selected** at the top of the list.
- **All:** tick nothing and press **Delete all past jobs**. If you typed something in the search box, only matching jobs are deleted.
- **One:** open it and press **Delete job**.

This permanently deletes the job's screenshots and removes it from your list. NOCA v0.0.2 has no way to delete its own text record, so your request and the answer stay inside its sandbox.

## Other questions

### Does it work on Mac or Linux?

It should, but we have only tested Windows 11 with WSL2, Docker Desktop and a Multipass virtual machine.

### Can it run several jobs at once?

No. NOCA allows one active job per sandbox, and each sandbox needs its own desktop. Extra jobs wait in the queue and run one after another.

### How do I report a problem?

[Open an issue](https://github.com/SpaceOceanCorp/noca-control-panel/issues). Leave out API keys and private screenshots. For problems with NOCA itself, use [NVIDIA's issues page](https://github.com/NVIDIA/NOCA/issues).
