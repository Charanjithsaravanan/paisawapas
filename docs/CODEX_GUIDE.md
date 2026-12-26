# Finish it with Codex in VS Code

## 1. Set up (15 min)

1. Install VS Code, Python 3.12 or newer, and Git.
2. Unzip the project and open the `paisawapas` folder in VS Code.
3. In the VS Code terminal (Windows):

       py -m venv .venv
       .venv\Scripts\python -m pip install -r requirements-dev.txt
       .venv\Scripts\python -m pytest
       copy .env.example .env
       .venv\Scripts\python -m uvicorn app.main:app --reload --env-file .env

4. Open http://127.0.0.1:8000 and click **Try sample statement**.
5. Install the **Codex** extension by OpenAI (`openai.chatgpt`) and sign in.
   OpenAI's pricing page lists the extension for Plus or API key. On a Free plan,
   use the Codex desktop app on the same folder; the prompts are the same.

Make a first git commit now, so you can undo anything Codex does:

    git init
    git add .
    git commit -m "Starter version"

## 2. Prompts, in order

Paste one at a time. Read the changes, run it, commit, then go on.

### Tonight

**A. Understand it**

> Read AGENTS.md and run the tests. Then explain what happens from "upload" to the
> rupee total, file by file, in simple words. Change nothing.

**B. Fit your bank** (first make `private/layout.csv` with your bank's header rows
and a few made-up lines; do not give Codex your real statement)

> Run app/statement.py and app/matcher.py on private/layout.csv. Fix anything read
> wrongly. Add a test with made-up rows in the same layout.

**C. Turn on the AI agent** (put your API key in `.env`, never in the chat)

> Write scripts/check_llm.py that loads .env, runs agent.run on the sample
> statement's cases and prints the mode and actions. Never print the key. If the
> mode is not "AI agent", find the cause from the logged error and fix it. Check
> the provider's current documentation for the model name.

**D. Deploy tonight, not at the end**

> Help me put this in a public GitHub repository and deploy it on Render using
> render.yaml. First confirm that .env, private/ and ml/real_test.csv are not
> staged.

In Render: New, Blueprint, pick the repository, set `LLM_API_KEY`.
A free service sleeps when idle and takes about a minute to wake, so open the link
before judging.

### Tomorrow

**E. Detect compensation already paid** (optional)

> In matcher.py, find a credit with the same reference, a different amount that is
> a multiple of 100. Show it as suggested compensation that the user must confirm.
> Write the tests first.

**F. Screenshot input** (optional, only if E and D are done by noon)

> Add an endpoint that sends a payment screenshot to the LLM and pre-fills the
> "add a failed payment" form. The user must check it before adding. Limit 2 MB and
> warn them to crop account numbers. Add tests with a fake LLM.

**G. Review**

> Act as a strict reviewer and hackathon judge. List bugs, security problems and UI
> problems on a 390 px screen, most serious first. Change nothing until I choose.

**H. Submission**

> Update README.md to match the code exactly, including limits. Then tighten the
> demo script in docs/FRAMEWORK.md to fit 3 minutes.

## 3. Measure real accuracy (20 min, do this yourself)

    .venv\Scripts\python ml\label_real.py private\my_statement.csv

Open `ml/real_test.csv`, correct every label, then:

    .venv\Scripts\python ml\train.py

Report that number to the judges. Do not commit the file.

## 4. Retrain with public merchant names (optional)

    .venv\Scripts\python ml\dataset.py --public-merchants
    .venv\Scripts\python ml\train.py

This download was not tested while building the project. If you use the new model,
run the tests again and update the "AI and data" section.

## If time runs out

Stop after D. What you have then is a working, deployed project.
