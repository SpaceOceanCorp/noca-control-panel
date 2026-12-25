# How to use Space Ocean Control Panel for NOCA

NOCA is an AI agent that uses a computer for you. You type a job, and it looks at a screen, clicks, types and runs commands on its own separate desktop. This page shows how to run it and what to type.

New here? Set up NOCA first with the steps in the [README](../README.md). For quick answers, see the [FAQ](faq.md).

## Start it

1. Run `python3 server.py`, or open the shortcut you made. The page opens at `http://localhost:8791`.
2. Paste your API key and press **Start**. To skip this next time, turn on **Save my API key** first.
3. Watch the steps on the right, and wait for the green **Ready** at the top. This takes a few seconds when NOCA's desktop is already on, and up to a minute when it has to start.

With a saved key you can skip steps 2 and 3, because NOCA gets ready as soon as the page opens. To stop that, turn off **Get NOCA ready when this app opens** in **Settings**.

If you started the app in a terminal window, keep that window open while you use it. The app stops by itself after you close the page. Opening `index.html` by itself does not work, because the page needs `server.py` running behind it.

## Run your first job

1. Open **Fill in an example** and choose **Look at the desktop**. It only takes a screenshot and describes it.
2. **Auto-approve browser and desktop actions** is already ticked. Untick it if you want to see and approve each action.
3. Press **Run**. A job can take about 20 seconds to start.
4. Read the answer. The steps, screenshots, activity and estimated cost are below it.

## While a job runs

| You want to | Do this |
|---|---|
| Let an action happen | Read what NOCA wants to do, then press **Allow** |
| Answer a question | Read it in the job, then type your answer in the box on the left and press **Send answer** |
| Refuse an action | Press **Don't allow** |
| Change direction or add something | Open the job, type in the box on the left and press **Send**. It works while NOCA is working, waiting or paused |
| Ask a follow-up when it has finished | Type in the same box and press **Run follow-up**. This starts a new job that knows the earlier request and answer |
| Start something separate | Choose **New job** above the box |
| Use the screen yourself | Open **Live screen** in the job, or **Desktop** at the top, then click and type on the picture. Press **Pause** first if NOCA is using it |
| See small text | Press **+** above the live screen, or hold Ctrl and scroll. **Fit** shows the whole screen again |
| Stop the questions | Tick **Auto-approve browser and desktop actions for this job** |
| Take a break | Press **Pause**, then **Resume** |
| End the job | Press **Stop job** |
| Line up more work | Type another job and press **Run**. It waits in the queue |

Jobs run one at a time because they share one desktop.

## Sign in to a website yourself

1. Press **Desktop** and open the website on the live screen.
2. Sign in by typing on the screen. This goes straight to NOCA's desktop, not to the model.
3. Run your job with auto-approve off.

NOCA's screenshots show whatever is on the screen, so use an account with limited access, and check that the website allows automated use. We have not tested whether sign-ins last between jobs or restarts.

## Work offline with your own model

1. Open **Settings** and press **Find models on this computer**. The app looks for Ollama, LM Studio and llama.cpp.
2. If your program is somewhere else, open **My models are in another program** and paste its address, such as `http://localhost:1234`.
3. Choose a model and press **Use this model**. The top of the page says **Ready, offline**.
4. Start with a small job, such as one terminal command.

NOCA needs a model that can use tools. Models that can't are marked "not usable". A model that can't see pictures can only try terminal jobs and reading web pages. Smaller models make more mistakes, so check the answer. To change between them later, press **Online** or **Offline** in **Settings**. The app won't switch while a job is active.

## Close or shut down

**Close the page** when you are done for now. The app stops unfinished jobs, clears the job list and quits by itself. Your key stays connected, so the next start is quick. Use **Save report** first for any answer you want to keep.

Press **Shut down** at the top to stop everything. It also closes NOCA's browser properly and disconnects the key. A saved key stays saved. The next start takes up to a minute.

## Choose how much it asks

| Setting | Good for |
|---|---|
| Nothing ticked | Anything new, or a site where a wrong click would matter |
| **Auto-approve browser and desktop actions** (the default) | Reading and checking websites you trust. NOCA's terminal tool still asks, but a desktop click could open a terminal window |
| **Auto-approve terminal commands too** | Only jobs you would be happy to leave alone. It does almost everything without asking |

A website check can ask dozens of times without auto-approve. With it on, NOCA can also click and type without asking, so say what it must not do. If NOCA can't tell whether an action worked, it asks about every action for the rest of that job.

## How long it takes and what it costs

Times and costs from our own jobs, using Claude Opus 5.5 at December 2026 list prices ($4 per million tokens in, $20 out). The first four ran **before** the app asked Claude to remember what it had read. The last one ran with it:

| Job | Time | Estimated cost |
|---|---|---|
| Run one terminal command | About 80 seconds, including waiting for approval | $0.08 |
| One screenshot, described | About 25 seconds | $0.17 |
| Two screenshots, with a correction and a pause | About 90 seconds | $0.51 |
| Website check with setup problems, stopped partway | About 16 minutes, much of it waiting for answers | $1.38 |
| News from three web pages and one search, with savings | About 2.5 minutes | $0.57 |

What to expect:

- A job can take about 20 seconds to start, or a minute or more when your computer is busy with other work.
- For websites, say "in the browser" and give the address. That uses NOCA's browser tool. Asking for Chrome by name can make it click around the desktop instead, which takes more steps.
- NOCA works in small steps: look, decide, act, look again. It is usually slower than doing one simple thing yourself. It helps most when a job is long or dull and you can leave it.
- Every approval waits for you, which is often the slowest part.
- Checking every page of a website can take many minutes. We have not finished a full one yet, so start with "Check the first three pages only."
- Longer jobs cost more per step, because NOCA sends the job's history to the model again each time. With Claude, the app cuts the price of that repeated part by at least 90 percent.

### What a longer job costs with each model

The Claude Opus 5.5 figures are from the news job above, which made 14 model requests. The others are estimates from its token counts:

| Model | Without savings | With savings |
|---|---|---|
| Claude Fable 5.2 | $2.53 | $1.10 |
| Claude Opus 5.5 (the default) or 5.6 | $1.26 | $0.57 |
| Claude Sonnet 5.6 | $0.63 | $0.28 |
| Claude Haiku 5.5 | $0.03 | $0.02 |

We have only tested Claude Opus 5.5. A cheaper model may need more steps or make more mistakes, so try it on a small job first. You can change it under **Online model** in **Settings**.

Planning and NOCA's final check are not repeated, so they cost the same as before. In that job, the final check was $0.25 of the $0.57.

Claude forgets what it read after about five minutes. If a job waits longer than that for your answer, its next step costs more.

### Compared with other options

| Option | How you pay | Best for |
|---|---|---|
| NOCA with an API key | Per job, as above | Occasional jobs on a separate desktop |
| [Claude Pro](https://claude.com/pricing) | $20 a month, with usage limits | Everyday questions, writing and coding |
| [Claude Max or Ultra](https://claude.com/pricing) | $100 or $200 a month, including the same amount in API credits | Heavy use. The credits could also pay for NOCA |
| [ChatGPT Plus](https://openai.com/chatgpt/pricing/) | $20 a month, with usage limits | Everyday questions and writing |

- **When NOCA saves money:** if you run fewer than about 40 to 120 jobs a month ($0.17 to $0.51 each), it costs less than a $20 plan. The plans also do much more than run jobs, so they are not a like-for-like swap.
- **When it does not:** if you already pay for a plan, NOCA's cost is on top of it.

Prices change, so check them before you decide.

## How to write a good request

Include these four things:

1. **Where to start:** a website, program or folder.
2. **What to do:** one clear task.
3. **What you want back:** a list, a table, a summary or a yes or no.
4. **What not to do:** for example, "Do not submit any forms."

| Instead of | Type |
|---|---|
| Check my site | Open example.com and visit every page in the main menu. List any broken links, missing images or typos, with the page each one is on. Do not submit any forms. |
| Research laptops | Compare three laptops under $800 using the makers' own websites. Make a table with price, memory, storage and weight. Include the links. Do not buy anything. |
| Clean up files | List the ten largest files in the home folder with their sizes. Do not delete or move anything. |

## What to type for the result you want

Change the parts in capitals. These are starting points, not promises: results depend on the model and the website, so check anything important.

### A list of problems

> Open WEBSITE and visit every page in the main menu. List broken links, missing images and typos, with the page each one is on. Do not submit any forms.

> Open WEBSITE and act like a first-time visitor. Tell me the five most confusing things, most serious first.

### A table

> Compare PRODUCT A, PRODUCT B and PRODUCT C using their official websites. Make a table with price, main features and limits. Include the links you used.

### A short summary

> Open WEBSITE and find the three newest articles about TOPIC. For each one, give me the title, date, link and a one-sentence summary.

### A yes or no

> Open WEBSITE and check whether PRODUCT is in stock. Answer yes or no first, then give the price and the link. Do not add it to a cart.

### Step-by-step instructions

> Open PROGRAM and find out how to do TASK. Write the steps as a numbered list that a beginner could follow. Do not save any changes.

### A file

> Create a text file called FILENAME on the desktop with a checklist for TASK. Then read it back to me.

The file stays on NOCA's desktop, so ask NOCA to include the contents in its answer if you need them.

### Facts about the computer

> Use the terminal to check how much disk space is free. Tell me the total, used and free space. Do not change anything.

### A test of a form or program

> Open TEST WEBSITE and fill in the sign-up form with made-up details. Tell me about any error messages or confusing labels. Stop before the final submit button.

Only test websites you own or have permission to test.

## What not to use it for

- Passwords, codes, card numbers or other sensitive information. Everything you type goes to your model provider and copies are kept. See [where it goes](faq.md#what-leaves-my-computer).
- Banking, purchases or sending messages.
- Private or restricted documents. Your requests and the screenshots go to your model provider.
- Getting past CAPTCHAs, logins or a website's rules.
- Anything where a mistake would be hard to undo.

Websites can contain text written to trick an AI. Read each approval before you press **Allow**.

## Save time

- **Fill in an example** has ready-made requests, plus any you saved. Change the parts in capitals and the example.com address.
- **Ctrl+Enter** runs the job.
- **Save request** keeps a request you use often.
- **Use again** copies an old job's request into the box.
- **Save report** downloads the request, answer, steps, activity and cost as a text file.
- Tick the box beside old jobs to delete just those, or press **Delete all past jobs** with nothing ticked. Screenshots are deleted for good.
- **Notify me when a job finishes or needs me** is under **Settings**.

## Keep the cost down

- Set **Pause the job at about $**. Resume the job if you want it to carry on; the limit does not apply again.
- Ask for one thing at a time.
- Answer NOCA's questions within about five minutes, while Claude still remembers the job.
- Say when to stop, for example "Check the first five pages only."
- Look at the estimated cost after a small job before you run a bigger one.
