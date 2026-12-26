# Auto Sub Resume

Paste a job post, get a resume made for that job (Word file + optional cover letter). Runs on your own computer, with a local AI or the AI of your choice.

> **Let's be honest: nobody likes to reads long stacked text anymore, so fo the sake of that I have written down an AI prompt that you can copy-pasete to your Chatbot who will break it down for you.
> Copy the block below, paste it into ChatGPT, Claude, Gemini or your own agent, and let it walk you through everything: what this does, how to set it up on *your* computer, and what to do when something goes wrong. Ask it anything.

```text
You are my guide for the open-source project "Auto Sub Resume" (github.com/younesaml/auto-sub-resume).
Explain it to me simply, then help me install and use it step by step. Ask what computer I have
(Mac/Windows/Linux, RAM) before giving setup steps. Keep answers short.

PROJECT FACTS
- What: local app that tailors a resume to one job post. Output: ATS-friendly Word (.docx) resume,
  optional cover letter, 0-100 match score, list of missing qualifications.
- Runs locally: a small Python server + a web page in the browser (127.0.0.1 only). Not a website.
- Rule: "exaggerate, never invent": presents real experience confidently; never adds fake jobs,
  degrees, certificates, licenses, tools or numbers.
- Design: Python does the thinking (job analysis, skill matching, experience ranking, scoring,
  missing items, fact-checking). The AI only writes sentences (headline, summary, bullets).
  Each AI bullet is tied to a real profile job by id; titles/companies/dates/skills/education are
  copied from the profile by Python. Every AI sentence is checked; unsupported tools/terms/numbers
  get one AI retry, then the user's original wording is restored and the removal is reported.

REQUIREMENTS
- Python 3.9+ (Mac often has it; Windows: python.org, tick "Add Python to PATH").
- Choose ONE AI provider (switch any time in Settings):
  a) Local AI via Ollama: free, private, offline. Needs ~8 GB RAM minimum (16 GB recommended),
     5-10 GB disk. Install from ollama.com/download, then e.g. `ollama pull qwen3:8b`
     (or `qwen3:4b` for 8 GB machines). ~1-3 min per resume.
  b) Google Gemini API key (free tier, daily limits; free-tier data may be used by Google).
  c) Claude API key (paid; claude-haiku-5-5 is under 1 cent per resume).
  d) OpenAI API key (paid).
- Optional: GitHub fine-grained token (Contents: read & write) for the "Save to GitHub" history button.

SETUP
1. Download: GitHub page -> Code -> Download ZIP (or git clone). Unzip.
2. Start: Mac double-click start.command (first time: right-click -> Open); Windows start.bat;
   Linux ./start.sh. First start installs 2 small packages (python-docx, certifi). Browser opens.
   Keep the terminal window open; close it (or Ctrl+C) to stop.
3. In the app: Settings -> pick provider -> Check -> pick model -> choose output folder -> Save.
4. Profiles -> New profile -> copy the provided prompt into your AI (or paste your resume text)
   -> paste the answer -> Read my profile -> check/edit the sheet -> Save. Prompt-format text is
   read by the app itself without AI; extras (licenses, awards) go to "Extra information".
5. New resume -> choose profile -> paste full job post -> (optional cover letter / 2 pages)
   -> Generate -> review score, missing items ("I have this" boxes -> Update resume) -> Open in Word.

PRIVACY
- Profiles, keys and settings stay in the local data/ folder (git-ignored, never uploaded).
- Resumes are saved only to the folder the user picks. Local AI sends nothing off the computer.

COMMON ISSUES
- "Ollama isn't running": open the Ollama app. "model isn't installed": `ollama pull <model>`.
- "usage limit" (Gemini): avoid preview models, try later, or switch provider.
- "didn't answer within 90 seconds": provider slow/down; retry or change model.
- Mac preview shows dates misaligned: only Quick Look; Word/Pages/Google Docs are correct.

CODE MAP (for developers)
ai.py (one class per provider, same interface) | engine.py (no-AI analysis, scoring, fact-check)
| tailor.py (pipeline) | profiles.py | docx_writer.py (Word template) | server.py | web/ (UI)
| github_save.py | tests/ (offline, fake AI/Ollama/GitHub: python3 -m unittest discover tests)
```

---

## The human version

- **Your profile is set up once.** Paste it, check it, and it's remembered. You can keep several, for example "IT" and "Electrical".
- **It sells your real experience, and never invents.** It presents what's in your profile as strongly as possible for each job (even when you're switching fields), but never makes up jobs, certificates, tools or numbers. It checks its own work like a recruiter, scores the match, and lists what the job asks for that your resume doesn't show. If you actually have one of those things, type one line and it adds it properly.
- **Optional cover letter.** Write a few notes in your own words, and it writes the letter.
- **Optional GitHub history.** One button saves each application to your private GitHub repo.
- **Runs on your own computer, with the AI of your choice.** Use a **local AI** (Ollama: free, private, works offline) or a cloud AI with your own key (Gemini free tier, Claude, ChatGPT). Your profile and keys stay with you.
- **The app does the thinking, the AI does the writing.** Matching, scoring, finding what's missing and fact-checking are done by the app itself. The AI only rewrites your sentences, and every sentence is checked against your profile before it reaches your resume.

---

## Before you start (one time, about 10 minutes)

### 1. Choose your AI

**Option A: local AI with Ollama (free, private, offline).** Recommended if your computer can run it:
- **Minimum:** 8 GB RAM and 5–10 GB free disk. 16 GB RAM recommended. Mac with Apple Silicon (M1 or newer), or a recent Windows/Linux PC (an NVIDIA graphics card makes it much faster).
- Install **Ollama** from [ollama.com/download](https://ollama.com/download) and open it.
- Download one model in Terminal (one time):
  ```bash
  ollama pull qwen3:8b
  ```
  `qwen3:8b` writes better (16 GB RAM); `qwen3:4b` is faster and fits 8 GB machines. Any installed Ollama model can be chosen in Settings.
- A resume takes about 1–3 minutes on a typical laptop.

**Option B: a cloud AI with your own key.** Faster, works on any computer:

#### Google Gemini (free tier)

1. Go to **[aistudio.google.com/apikey](https://aistudio.google.com/apikey)** and sign in with a Google account.
2. Click **Create API key** and copy it.

That's free, with no credit card. The free plan allows a limited number of requests per day, which is enough for a few resumes a day. Each resume uses 1–3 requests.

> **Prefer Claude or ChatGPT?** They're paid, pay-as-you-go. The cheapest good option is Claude with the model **claude-haiku-5-5**, which costs less than 1 cent per resume. Get a key at [console.anthropic.com](https://console.anthropic.com/settings/keys) (Claude) or [platform.openai.com](https://platform.openai.com/api-keys) (ChatGPT), and choose that provider in Settings.
>
> **Privacy note:** on Gemini's *free* plan, Google may use what you send to improve its products. The paid options don't train on your data by default.

### 2. Make sure Python is installed

- **Mac:** usually already there. If the start file says Python is missing, install it from [python.org/downloads](https://www.python.org/downloads/).
- **Windows:** install it from [python.org/downloads](https://www.python.org/downloads/) and **tick "Add Python to PATH"** during setup.

Python 3.9 or newer works.

### 3. Download Auto Sub Resume

On the project's GitHub page, click **Code → Download ZIP**, then unzip it somewhere easy to find, like your Documents folder.

---

## Start it

- **Linux:** in a terminal, run **`./start.sh`**.
- **Mac:** double-click **`start.command`**.
  The first time, macOS may say it's from an unidentified developer. Right-click the file, choose **Open**, then click **Open** again. You only need to do this once.
- **Windows:** double-click **`start.bat`**.

The first start takes about a minute while it sets itself up. Then your browser opens Auto Sub Resume.
**Keep the small black window open while you use it.** Close it when you're done.

## First-time setup in the app

1. **Settings:** pick your AI. For local AI, choose **Local AI with Ollama**, click **Check**, and pick your model. For a cloud AI, paste your key and click **Check**. Then **choose a folder** for your resumes and click **Save settings**.
2. **Profiles → New profile:**
   - Click **Copy prompt** and paste it into ChatGPT, or any AI that knows you. You can also skip this and paste your current resume's text.
   - Paste its answer back, give the profile a name, and click **Read my profile**. Text in the prompt's format is read instantly by the app itself, with no AI needed. Anything extra (volunteering, awards, licenses…) goes under **Extra information**.
   - **Check everything on the sheet** and fix anything that's wrong. The app only ever uses what's written there.
   - Click **Save profile**.

## Making a resume

1. **New resume:** pick a profile and paste the job description.
2. Optional: turn on **Add a cover letter** and add a few notes, or turn on **Allow 2 pages**.
3. Click **Generate resume**. A timer shows the progress: about 20–60 seconds with a cloud AI, 1–3 minutes with local AI. If a cloud AI doesn't answer within 90 seconds (local: 4 minutes), the app stops and tells you.
4. Check the preview, the **match score**, and the list of **what the job asks for that isn't on your resume**. Each item says why: not in your profile (you may still have it), in your profile but left out, or something your profile shows you don't meet yet (like years of experience).
   - Have one of those things? Type it in one line, then click **Update resume**.
   - **Fact-check:** if the AI wrote something that isn't in your profile, the app removes it (or keeps your own wording) and lists it, so you stay in control.
5. Click **Open in Word**, give it a final read, and send it.

Files are named like `Company – Role.docx` and saved in the folder you chose.

---

## Optional: Save to GitHub

This keeps a history of every application (resume, cover letter, job description and score) in a **private** repo on your GitHub. No Git commands are needed; it's one button.

1. Go to GitHub → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
2. Name it "Auto Sub Resume" and pick an expiration date.
3. Under **Repository access**, choose one of:
   - **All repositories**: the app can then create the private repo for you on the first save.
   - **Only select repositories**: create an empty **private** repo named `auto-sub-resume-history` on GitHub first (tick "Add a README file"), then select it here.
4. Under **Permissions → Repository permissions**, set:
   - **Contents: Read and write** (required)
   - **Administration: Read and write** (only if you chose "All repositories", so the app can create the repo)
5. Click **Generate token** and copy it. Paste it into the app's **Settings → GitHub token**.

Each **Save to GitHub** click creates one commit, with a message listing the match score, what the AI changed, what's still missing, and your own note.

> Treat tokens and keys like passwords: never share or post them. If one leaks, delete it on the website and make a new one.

---

## Where your things are kept

| What | Where |
|---|---|
| Your resumes and cover letters | The folder you chose in Settings |
| Your profiles, settings and keys | The `data/` folder inside Auto Sub Resume, only on your computer and never uploaded (it's in `.gitignore`) |
| GitHub history (optional) | Your private repo on GitHub |

## Troubleshooting

| Problem | Fix |
|---|---|
| "didn't accept your key" | Copy the key again in Settings, or create a new one |
| "reached the usage limit" | The free Gemini plan has a daily limit per model. Avoid "preview" models (tiny limits): pick **Recommended** or **gemini-2.5-flash**, try later, or switch to Claude Haiku |
| "didn't answer within 90 seconds" | The AI service is slow or down. Try again, or pick another model or provider in Settings |
| "doesn't know that model" | Settings → **Check** → pick a model from the list |
| "Ollama isn't running" | Open the Ollama app (or run `ollama serve`), then click **Check** in Settings |
| "model … isn't installed" | In Terminal run `ollama pull <model>` (e.g. `ollama pull qwen3:8b`), or pick an installed one |
| Local AI is slow or answers poorly | Try a smaller model (faster) or a bigger one (better), close other apps, or use a cloud AI |
| Page says it can't reach Auto Sub Resume | The black window was closed. Double-click the start file again |
| Dates don't line up on the right in the Mac preview | That's only the quick preview. Open the file in Word, Pages or Google Docs |

---

## For developers

| File | What it does |
|---|---|
| `autosubresume/ai.py` | The **only** file that talks to an AI. One small class per provider (Ollama, Gemini, Claude, OpenAI) with the same interface; add a provider (e.g. LM Studio) without touching anything else |
| `autosubresume/engine.py` | The Python brain, no AI: reads the job, matches it to your profile, ranks experience, scores, finds what's missing, and fact-checks every AI sentence |
| `autosubresume/profiles.py` | The profile prompt, reading the prompt's format without AI (AI only for other text), merging, and saving profiles |
| `autosubresume/tailor.py` | The pipeline: Python analyses → AI writes (bullets tied to your real jobs by id) → Python fact-checks (one retry, then falls back to your own words) → Python assembles the resume |
| `autosubresume/schemas.py` | The exact shape of every AI answer |
| `autosubresume/docx_writer.py` | The Word template (edit `STYLE` to change the look) |
| `autosubresume/github_save.py` | The "Save to GitHub" button (GitHub's web API, one commit per save) |
| `autosubresume/server.py` | The local server behind the page (127.0.0.1 only, secret per-session key) |
| `web/` | The page: `index.html`, `style.css`, `app.js` |
| `tests/` | Offline tests with a fake AI, a fake Ollama and a fake GitHub |

Run the tests (free, no keys or internet needed):
```bash
python3 -m unittest discover tests -v
```

Run from a terminal instead of the start file:
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m autosubresume
```
