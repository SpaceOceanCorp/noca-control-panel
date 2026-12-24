# How to use NOCA Control Panel

NOCA is an AI agent that uses a computer for you. You type a job, and it looks at a screen, clicks, types and runs commands on its own separate desktop. This page shows how to run it and what to type.

New here? Set up NOCA first with the steps in the [README](../README.md). For quick answers, see the [FAQ](faq.md).

## Start it

1. Run `python3 server.py`, or open the shortcut you made. The page opens at `http://localhost:8791`.
2. Paste your API key and press **Start**.
3. Wait for the green **Ready** at the top.

Keep the terminal window open while you use the app. Opening `index.html` by itself does not work, because the page needs `server.py` running behind it.

## Run your first job

1. Press **Fill in a safe first job**. It only takes a screenshot and describes it.
2. Leave "Don't ask me to approve actions during this job" unticked.
3. Press **Run**. A job can take about 20 seconds to start.
4. Read the answer. The steps, screenshots, activity and estimated cost are below it.

## While a job runs

| You want to | Do this |
|---|---|
| Let an action happen | Read what NOCA wants to do, then press **Allow** |
| Refuse an action | Press **Don't allow** |
| Change direction | Type in the correction box and press **Send correction** |
| Take a break | Press **Pause**, then **Resume** |
| End the job | Press **Stop job** |
| Line up more work | Type another job and press **Run**. It waits in the queue |

Jobs run one at a time because they share one desktop.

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

- Passwords, banking, purchases or sending messages.
- Private or restricted documents. Your requests and the screenshots go to your model provider.
- Getting past CAPTCHAs, logins or a website's rules.
- Anything where a mistake would be hard to undo.

Websites can contain text written to trick an AI. Read each approval before you press **Allow**.

## Save time

- **Save this request** keeps a request you use often.
- **Use this request again** copies an old job's request into the box.
- **Save report** downloads the request, answer, steps, activity and cost as a text file.
- **Delete job** and **Delete past jobs** clear old work from your list. Screenshots are deleted for good.
- **Notify me when a job finishes or needs me** is under **Settings**.

## Keep the cost down

- Ask for one thing at a time.
- Say when to stop, for example "Check the first five pages only."
- Look at the estimated cost after a small job before you run a bigger one.
