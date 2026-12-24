# Frequently asked questions

For step-by-step help and example requests, see [How to use NOCA Control Panel](how-to.md).

## The basics

### What is NOCA?

[NOCA](https://github.com/NVIDIA/NOCA) is NVIDIA's open source computer-use agent. It looks at a screen, decides what to do, then clicks, types or runs commands.

### What is NOCA Control Panel?

A local web page for running NOCA without typing commands. Space Ocean made it. It is not an NVIDIA product.

### Is it a chatbot?

No. A chatbot answers questions. NOCA does tasks on a computer. For a quick question, a chatbot is faster and cheaper.

### Which AI does the thinking?

The one you choose when you set up NOCA. We have only tested Claude. **Settings** shows the model you are using.

### Can I just open the HTML file?

No. The page needs `server.py` running behind it. Run `python3 server.py` and the page opens by itself.

## Cost

### Is the app free?

Yes, the app and NOCA are free. Your model provider charges you for each job.

### What does a job cost?

Our small test jobs cost about $0.08 to $0.51 with Claude Opus 5.5 at December 2026 prices. Longer jobs cost more. The app shows an estimate for models it has prices for, and your provider's bill is the real figure.

### Does a Claude subscription cover it?

Not directly. NOCA uses an API key, which is billed separately. Some Claude plans include monthly API credits, so check [Claude's pricing page](https://claude.com/pricing).

## Privacy and safety

### Is my API key saved?

Not by this app. It passes the key to NOCA's router, so you enter it again after a restart. The key box always looks empty, even when a key is in use. **Model connection: on** in Settings means NOCA is connected.

### Can NOCA see my own files or screen?

It works on the virtual machine you linked to it, not on your main desktop. It can see whatever is on that machine, including any folder you share with it, so keep private files off it.

### What leaves my computer?

Your requests, NOCA's screenshots and the output of its commands go to your model provider. NOCA also visits any websites the job needs.

### Will it ask before doing things?

NOCA decides which actions need approval, and the app shows them with **Allow** and **Don't allow** buttons. It does not ask about everything. Ticking "Don't ask me to approve actions during this job" turns the questions off for that job.

### Can other people on my network open the page?

No. It only accepts connections from your own computer.

## Problems

### The page is missing the logo or the key box

An older copy of the app is still running. Close the app's window and its terminal window, then open it again.

### It says "Paste the new API key first"

You pressed **Replace key** with an empty box. If the top of the page says **Ready**, your key is already working and you can ignore the message.

### My job failed with error 400

Your provider refused the request. Check that your API credit has not run out. With Claude, NOCA v0.0.2 also leaves out a required setting ([NVIDIA/NOCA#125](https://github.com/NVIDIA/NOCA/issues/125)). The app adds it before each job.

### The NOCA desktop can't be reached

Check that its virtual machine is running, then press **Start**. On Windows, the app may show one line to run in PowerShell as administrator.

### The sandbox will not start on Windows

NOCA v0.0.2 has a bug with WSL2 and Docker Desktop. [NVIDIA/NOCA#121](https://github.com/NVIDIA/NOCA/issues/121) has the cause and a patch.

### My job seems stuck

Look for a question waiting for your answer. If there is none, check **Activity** for the last thing it did. You can send a correction, or stop the job.

### I closed the app. What happened to my jobs?

A job that had already started keeps running in NOCA. Jobs still waiting in the queue are lost.

### Can I delete old jobs?

Yes. Open a finished, failed or stopped job and press **Delete job**, or press **Delete past jobs** under the list. If you typed something in the search box, only the matching past jobs are deleted.

This permanently deletes the job's screenshots and removes it from your list. NOCA v0.0.2 has no way to delete its own text record, so your request and the answer stay inside its sandbox.

## Other questions

### Does it work on Mac or Linux?

It should, but we have only tested Windows 11 with WSL2, Docker Desktop and a Multipass virtual machine.

### Can it run several jobs at once?

No. They share one desktop, so they run one after another.

### How do I report a problem?

[Open an issue](https://github.com/SpaceOceanCorp/noca-control-panel/issues). Leave out API keys and private screenshots. For problems with NOCA itself, use [NVIDIA's issues page](https://github.com/NVIDIA/NOCA/issues).
