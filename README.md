
# Lumisk: a multi-model AI engine

Lumisk is one chat app that works with many AI models together. Each request is
classified (what kind of task, how hard). It is then routed to the model with the best
mix of quality, reliability, speed and cost. Big jobs like a website are split across a
team of models: planner, copywriter, designer, coder and reviewer. If a model fails,
the engine moves to the next one, mid-answer if needed. A robot called Pip shows what
the engine is doing, live.

You can also pick a model yourself, attach images, files and whole folders, dictate or
hold a spoken conversation, and switch plugins such as web search on or off.

The brand name (`NEXT_PUBLIC_BRAND_NAME`) and the robot's name (`NEXT_PUBLIC_ROBOT_NAME`)
are set in `.env`.

> **Status: Phase 1 MVP, running locally.** Until you add a real API key, answers come from
> built-in **simulators** clearly labelled "sim". Their text is generated locally, not by an AI.
> See [What's real and what isn't](#whats-real-and-what-isnt).

---

## Quick start

Requirements: **Node.js 20+** and **Python 3.10+**.

```powershell
npm run setup   # .env with fresh secrets, Python venv + engine packages, npm packages
npm run dev     # engine on 127.0.0.1:8000 + web app on http://localhost:3000
```

Open **http://localhost:3000**.

* Save a file under `engine/app` and the engine restarts by itself (about 2 seconds); the
  web app keeps running and hot-reloads as usual.
* Visitors get **3 free messages** without an account.
* In development, **the first account you create becomes the admin** (open `/admin`).
  For production, list admins in `ADMIN_EMAILS`.
* **Only this computer can open it.** To try it on a phone on the same Wi-Fi, start it with
  `npm run dev -- --network` (or `npm run fast -- --network`). Sign-in links are then no longer shown on
  the page, so set up email first. On a network you share with others, leave it off.
* Optional: `npm run seed` creates two demo logins (`admin@demo.test` and `user@demo.test`) and prints
  their new password once (or set your own in `SEED_PASSWORD`). They only work on this computer, are never
  created online, and don't take your "first account becomes admin" slot.

Other scripts:

| Command | What it does |
|---|---|
| `npm run dev:web` / `npm run dev:engine` | Start only one half |
| `npm test` | Engine tests (routing, failover, ledger, plugins, voice, code check, providers, API, admin) + TypeScript check |
| `npm run typecheck` | TypeScript only |
| `npm run check:secrets` | Looks for API keys in the project files and the production build (never prints them) |
| `npm run fast` | **Fast mode**: runs Lumisk as an optimised production build (pages open instantly, far less memory than `npm run dev`). Builds once, and again only after the code changes |
| `npm run build` then `npm start` | Production build of the web app |

---

## Adding your API keys, one at a time

1. Open `.env` in the project root.
2. Paste a key on its line, for example `ANTHROPIC_API_KEY=...`, and save.
3. Within about 10 seconds the engine picks it up. It tests the key, discovers the
   provider's models and starts routing to them. **No restart needed.**
   The admin dashboard → **Providers** shows it as connected.

You can also paste a key in **Admin → Providers → Connect a provider**. Keys added there
are tested once, stored **encrypted** (Fernet, derived from `ENGINE_SECRET`), and only
ever shown masked.

| Provider | Variable |
|---|---|
| OpenAI | `OPENAI_API_KEY` |
| Anthropic (Claude) | `ANTHROPIC_API_KEY` |
| Google Gemini | `GEMINI_API_KEY` |
| Groq | `GROQ_API_KEY` |
| DeepSeek | `DEEPSEEK_API_KEY` |
| Mistral | `MISTRAL_API_KEY` |
| xAI | `XAI_API_KEY` |
| Perplexity | `PERPLEXITY_API_KEY` |
| Alibaba Qwen (DashScope, international) | `DASHSCOPE_API_KEY` |
| Moonshot AI (Kimi) | `MOONSHOT_API_KEY` |
| Cohere | `COHERE_API_KEY` |
| Z.ai (GLM) / MiniMax | `ZAI_API_KEY` / `MINIMAX_API_KEY` |
| OpenRouter (aggregator, hundreds of models) | `OPENROUTER_API_KEY` |
| Together AI / Fireworks AI / Cerebras | `TOGETHER_API_KEY` / `FIREWORKS_API_KEY` / `CEREBRAS_API_KEY` |
| DeepInfra / SambaNova / NVIDIA NIM | `DEEPINFRA_API_KEY` / `SAMBANOVA_API_KEY` / `NVIDIA_API_KEY` |
| Hugging Face (Inference Providers) / Hyperbolic | `HUGGINGFACE_API_KEY` / `HYPERBOLIC_API_KEY` |
| Vercel AI Gateway / Requesty (gateways to many providers) | `AI_GATEWAY_API_KEY` / `REQUESTY_API_KEY` |
| Novita AI / Nebius Token Factory / SiliconFlow | `NOVITA_API_KEY` / `NEBIUS_API_KEY` / `SILICONFLOW_API_KEY` |
| Baseten / Chutes / Featherless AI (flat monthly plan) | `BASETEN_API_KEY` / `CHUTES_API_KEY` / `FEATHERLESS_API_KEY` |
| Cloudflare Workers AI (free daily allowance) | `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_ACCOUNT_ID` |
| Scaleway / OVHcloud AI Endpoints (free tiers) | `SCALEWAY_API_KEY` / `OVH_AI_ENDPOINTS_ACCESS_TOKEN` |
| ModelScope / Zhipu BigModel / Tencent Hunyuan (free tiers) | `MODELSCOPE_API_KEY` / `ZHIPU_API_KEY` / `HUNYUAN_API_KEY` |
| iFlytek Spark / Baidu Qianfan (free tiers) | `SPARK_API_KEY` / `QIANFAN_API_KEY` |
| LLM7.io / Pollinations (free; a token raises the limit) | `LLM7_API_KEY` / `POLLINATIONS_API_KEY` |
| Ollama (local models) | nothing: auto-detected at `OLLAMA_URL` |
| Any other OpenAI-compatible server | nothing: **Admin → Providers → Add an OpenAI-compatible server** |

* **Several keys for one provider:** use the plural variable, comma-separated
  (`OPENAI_API_KEYS=key1,key2`). Keys rotate, and a rejected or rate-limited key cools
  down automatically.
* **Simulators switch off by themselves** once a real model is connected
  (`MOCK_PROVIDERS=auto`).
* **Anthropic:** Claude Opus, Sonnet and Fable models run with server-side refusal
  fallbacks enabled (beta `server-side-fallback-2026-07-01`, `fallbacks: "default"`).
  When any model declines a request, the engine returns that answer as is. It never
  re-sends the request to other providers to get around the refusal.
* **Any other OpenAI-compatible server**, such as a provider that isn't listed or LM Studio,
  vLLM, llama.cpp or a LiteLLM proxy on your own machine, can be added from **Admin →
  Providers** with a name, base URL and optional key. It's tested before anything is saved
  and its models are discovered from `/models` (or typed by hand when the server doesn't
  list them).
  * Remote servers must use https on a public address; plain http works only for this
    machine (localhost). Addresses on a private network are refused.
  * Its key is encrypted like any dashboard key. A server on this machine counts as local:
    no spend, longer wait for the first token.
  * To ship a provider in the catalog instead, add one `ProviderSpec` entry to
    [`engine/app/providers/catalog.py`](engine/app/providers/catalog.py).
* **Hugging Face** uses its own variable, not `HF_TOKEN`, so a token you made for downloading
  models doesn't start paying for inference.

> Before launch, check each provider's terms of service about reselling or aggregating
> access to their models.

---

## The app: chats, projects, library, styles, themes

* **Sidebar** (collapsible): New chat, Search (Ctrl/⌘ K), Chats, Projects, Library, Scheduled,
  Plugins, then
  Starred and Recents. Each chat's menu: star, rename, add to a project, share, delete. The account
  menu has Settings, the theme (Light, the default, Dark or System), your plan, Help and Sign out.
* **Projects** (`/projects`): a folder of chats with **instructions** every chat in it follows and
  **knowledge** (uploaded files or pasted text, up to 30 documents) the models read as data. Start a
  chat from the project page, or move any chat in from its menu. Deleting a project keeps its chats.
* **Library** (`/library`): every website, image and set of agent files the models made, by chat.
* **Temporary chats**: the ghost button on a new chat. It stays out of your history, search and
  Library, and is deleted when you leave it (or within a day). Database backups made meanwhile keep
  it until they expire.
* **Edit a message**: hover your last message and choose Edit; saving replaces the answer too.
* **Opening the link**: signed-in people go straight to their chat. Everyone else gets the front page,
  where the message box opens the real chat (`/?home` shows the front page to members as well).
* **Styles**: Normal, Concise, Explanatory or Formal answers, picked from the tools button in the message
  box, together with the mode and Team.
* **Sign-in**: email + password, a one-time **email sign-in link** (no password; in development
  without an email service the link appears on the page), and **Continue with Google** once
  `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` are set (redirect URI:
  `{PUBLIC_URL}/api/engine/auth/google/callback`). New accounts from Google or a link count as
  confirmed; a guest's chats move to the account.

---

## Plugins: skills, GitHub repositories, apps

The **Plugins** page (`/plugins`) has four tabs:

* **Skills** are instructions the engine follows when a request calls for them. 19 are built in (each
  can be switched off). Write your own, or import a `SKILL.md` from a public GitHub repository. The
  engine picks at most two per message; typing `/skill-name` picks one yourself.
* **GitHub** connects public repositories. Choose them from the **+** menu under the message box and
  the engine reads the files your question needs. Private repositories aren't supported.
  `GITHUB_TOKEN` raises GitHub's rate limit.
* **Apps** connects remote MCP servers (Streamable HTTP, https, public addresses only). Pick one from
  the list and sign in on the app's own page (OAuth with PKCE), paste a token, or add any server by its
  address. Sign-ins and tokens are stored encrypted. A request that needs an app uses it by itself, in any
  mode. Reading is free; sending, posting and changing ask first, and **Work without asking** switches that
  off per app. Deleting and paying always ask.
  * One Zapier or Composio sign-in covers most apps (Gmail, YouTube uploads, WhatsApp Business, Instagram).
  * Connecting Gmail, Calendar or Drive directly needs a Google OAuth client. The page shows the steps and
    the redirect URI: `{PUBLIC_URL}/api/engine/apps/signin/callback`.
* **Tools** are the ones that run by themselves: web search, reading links, calculator, date and time.

Repository files and app results reach the models as data, not as instructions. Skills are instructions,
so read one before you import it.

## Scheduled tasks

**Scheduled** (`/scheduled`) runs a request by itself: once, hourly, daily, on weekdays or weekly. Make one
there or in a chat ("every weekday at 8, summarise my unread email"). Each run writes to its own chat. Tasks
run only while the engine is running, and a step that needs an OK is skipped if nobody answers. Up to 20 per
member; `ROUTINES=off` turns the scheduler off. Code: `engine/app/routines.py`.

---

## How it thinks, and how it builds websites

* **A brief, only when it helps.** Websites, long messages (over 900 characters) and requests the
  classifier isn't sure about are first read by a fast model that writes down the goal, the must-haves
  and its assumptions. Clear requests skip this step and start answering at once. If the fast model is
  slow or fails, the step is skipped.
* **Exact tools.** Letter, word and vowel counts, weekdays and day differences are worked out in code
  (`exact.py`) and handed to the model, so they are never guessed. Short maths and logic questions count
  as at least medium, so they get a model that thinks.
* **Speed that's measured.** The engine remembers how fast each model starts (also across restarts,
  in the `model_stats` setting). A model that goes quiet well past its usual start gets a backup in
  parallel, and a backup that is also stuck gets another. The first to answer wins.
* **Apps get built, not described.** "Build a fitness app", "make me a habit tracker" or "don't give me code,
  show me the app" go to the builder (a named stack like Python or Flutter stays a code answer). One strong
  model builds a working single-file app: real screens, saved data, reminders, no marketing page. Before
  delivery the code is read (never run) for the two mistakes that leave an app blank: elements or objects
  the script uses but never creates. If one is found, a model fixes it first.
* **Dead ends are remembered.** An account with no credit is skipped for 1 hour, then 2, then 4
  (up to a day) each time it is still empty, and a rejected key stays parked for a day. Both survive
  a restart, so a short "hi" goes straight to a working model instead of trying empty ones first.
  Small talk also avoids models that think before answering.
* **Checks that correct.** On hard answers and maths, a different model looks for mistakes. If it
  finds one, the strongest model works it out again and either keeps the answer or replaces it,
  and the receipt says which.
* **Formulas** are shown as real maths (KaTeX). A single `$` never starts one, so prices stay text.
* **Each model's own thinking.** Models with a reasoning setting get one that matches how hard the
  request is. Models without one are asked to think first on harder requests. The thinking is shown in
  a block that folds away, and is kept out of the answer itself.
* **It asks before a vague build.** "Let's build a website" gets two or three short questions (1 credit), and the next message is
  the answer; "you decide" builds straight away. A named subject ("a website for my gym") is enough to start. Talking about a
  website ("what is a landing page?", "my website is slow") never builds one. Typos, Hinglish and Hindi are read too.
* **It shows what it understood.** Requests with several parts are first turned into a list of every detail; builders get that
  list to tick off, and a finished site or app starts with "What I understood" and "What I assumed".
* **A few words are enough.** When your computer is connected, short, half or misheard commands ("the second one", "too loud",
  "youtube kholo") are read together with what was said before, and a quick model decides whether something has to be done or
  answered. Plain questions and clear commands skip this step. Deleting and running commands still ask first.
* **The best models for real work.** When the plan includes them and the account has credit, medium and hard jobs go to the strongest
  models there are (Claude Fable and Opus, GPT-6). OpenRouter's credit is looked up at every start and in the health loop.
* **Websites** start from one of ten art directions picked for the subject, with a written quality bar.
  A site that comes back plain gets a second pass before you see it as finished. Photos are real CC0 photos
found through Openverse (no key needed; `SITE_PHOTOS=off` turns them off), and picture links a model made
up are swapped for real ones. For a larger choice, set `PEXELS_API_KEY`
  or `UNSPLASH_ACCESS_KEY`.
* Code: `engine/app/engine/{understand,thinking,skills,design,addons}.py`, `engine/app/{github,mcp}.py`.

---

## Agent mode (Terminal, Browser, Files)

Bigger jobs start with a plan of up to 10 steps, ticked off in the chat. Before the agent may say it is done,
the files it wrote are read (never run) by `agent/check.py`: missing files, cut-off code, brackets that don't
match, links to files nobody wrote, and scripts that look for elements the page doesn't have. What is found
goes back to the model to fix.

Pick **Agent** in the mode menu (or type `/agent`) and the model works step by step, like
Claude Code: it runs commands, writes and reads files, opens web pages, searches (when a search
key is set) and previews web apps it starts. The **Computer** panel beside the chat shows the
Terminal, the Browser and the Files, and a timeline in the message lists every step.

* **Real sandbox:** add `E2B_API_KEY` (https://e2b.dev, free credits to start). Each
  conversation gets a private Linux microVM in E2B's cloud. It pauses after
  `SANDBOX_IDLE_MINUTES` (paused sandboxes aren't billed) and wakes with its files.
  Commands never run on this server, and the sandbox can't reach your network.
* **Without a key:** development uses a demo sandbox (files work, programs don't run);
  production keeps Agent mode off. `SANDBOX=off` turns it off everywhere.
* **Limits:** `AGENT_MAX_STEPS`, `AGENT_BUDGET_SECONDS`, `SANDBOX_COMMAND_TIMEOUT_SECONDS`,
  one sandbox per free user (three on paid plans), and a usage-policy guard that blocks
  mining, flooding and scanning. Sandbox time is billed in credits like model use.
* Guests are asked to create a free account first. Code lives in `engine/app/agent/`
  (sandbox, tool tags, loop) and `src/components/chat/{AgentTimeline,ComputerPanel}.tsx`.

### The Lumisk app: "hey Lumisk" (Windows)

```
npm run app:build      builds desktop/dist/Lumisk.exe (uses the compiler that comes with Windows)
npm run app:test       checks commands, the wake word and answers with generated speech
node scripts/app.mjs --test hands      presses and types in a small test window
node scripts/app.mjs --test browser    one real search, in a private browser window of its own
```

Open `desktop/dist/Lumisk.exe` once. It sits by the clock, starts with Windows, starts Lumisk itself in the
background, and waits for **"hey Lumisk"**. You can say what you want in the same breath, or wait for its hi.
`Ctrl+Alt+L` does the same without the wake word; `Ctrl+Alt+K` opens a box to type a command.

**It learns your voice.** The first time, it asks you to say "hey Lumisk" four times (later: "learn my voice", or its
menu). Windows' own recogniser only knows American speech; this compares every sound with how *you* say it, on this
computer. If it misses you and you press the shortcut right after, that miss becomes one more example. What it keeps
(`voice.json` in `.lumisk-app` in your user folder) is a table of numbers, not a recording. "Forget my voice" deletes it.
Very similar words ("hey Louis") can still wake it now and then.

| Say | What happens |
| --- | --- |
| "open Claude and type hi" ("… and send it" presses Enter) | opens the app, waits for its window, types there. If another window is in front it types nothing and says so |
| "open Notepad and write a short poem about rain" | the engine writes it, the app types it on a new page |
| "search YouTube for lofi", "volume 40", "next song", "take a screenshot", "lock the laptop" | done at once, on this computer |
| "remind me in 10 minutes to call mum", "set a timer for 5 minutes" | speaks up when it's time; missed ones are read out when it starts |
| "good morning", "system status", "how much battery" | a short spoken briefing |
| "remember that my locker is 45", "what do you remember" | notes, kept on this computer |
| "when I say movie time, open Netflix and set the volume to 60" | teaches it a routine |
| "summarize this", "translate this to Hindi", "read this" | works on the text you selected in any program |
| "look at my screen", "what does this error mean" | sends one picture of the screen with your question |
| "what am I holding", "what do you see" | opens the camera for a moment, shows what it sees, closes it, and answers |
| "make a picture of a tiger in the rain", "create a short video about the monsoon" | makes it in the background and opens it when it's ready, saved in `Documents\Lumisk Projects\Pictures` or `Videos`. Pictures come from a picture model (Cloudflare's free FLUX first); when none is free, a text model draws it as SVG. Videos are made by Lumisk itself (below) |
| "make it portrait", "use blue colours", "try it again" (just after a picture or video) | makes the same picture or video again with that change, keeping what you asked for before |
| "what's 15 percent of 2400", "23 times 47", "square root of 144" | works it out at once on this computer, no model needed |
| "turn on dark mode", "how much space is left", "turn bluetooth on" | done at once by Windows itself. Turning Wi-Fi off asks first (Lumisk would lose its connection); if Windows won't let it, the right Settings page opens |
| "tomorrow at 9 open YouTube", "every morning at 9 tell me the weather" | the engine schedules it and does it by itself then (one-off or repeating). "remind me in 10 minutes to …" stays on this computer |
| "open your browser", "use your browser and go to wikipedia.org" | opens Lumisk's own browser window: a separate profile (Edge opens it InPrivate), so your tabs, history and sign-ins aren't touched. Research uses it too |
| "go back", "that's all", "bye" | ends the conversation. Until then it stays listening after each job (see "Staying" below) |
| "research the best phones under 20000", "dig into …", "tell me everything about …" | searches in a browser window of its own (or with your search key, if you added one), reads up to seven pages at once, tells you the answer and opens a report with its sources, saved in `Documents\Lumisk Projects\Research` |
| "build me a website for a coffee shop", then "make it darker" | builds it while a small panel shows the steps, saves it in `Documents\Lumisk Projects`, opens it, and changes the same page when you ask (the version before stays as `previous.html`) |
| "write a Python program that renames my photos" | the engine makes a project folder on this computer, writes the files, runs them and fixes what fails. Running commands asks you first |
| "open github.com/vercel", "open the second result", "go back", "new tab", "close this tab" | works in your browser at once |
| "click Sign in", "type Asha in the name box", "tick weekly email" | presses and fills in things by their name, in any program that describes its window to Windows (most do; many games don't). A name heard a little wrong ("subscibe") still finds it |
| "open Claude and connect my YouTube channel to it" | a bigger job: it opens Claude while you're still talking, looks up how if it isn't sure, says in one line what it will use, does the steps on the screen, hands over to you for signing in or codes ("Your turn: … say done"), checks it works and says "Done" |
| a long job ("sort my Downloads by type") | works in the background with a small panel, says when it's done, and goes on by itself when the engine stops at its step limit. You can talk about other things meanwhile |
| "what are you working on", "stop the task" | tells you, or stops it. A second job waits for the first |
| anything else | goes to the engine, which answers or does it through Lumisk Link |

* **Hands.** It reads a window's buttons, boxes and links the way a screen reader does, in well under a second, instead
  of taking a picture and guessing where to click. Things a window doesn't list (an icon, a picture) the engine finds in
  one picture of the screen ("tap the round + button"). Granting another app access to an account, or accepting terms,
  always comes back to you.
* **Its own pointer.** A small gold arrow glides to whatever Lumisk presses, with the name beside it, and shows the tap,
  so you can follow along. Clicks go through it, it's left out of screenshots, and when it has to use the real mouse
  yours goes back where it was. "Show Lumisk's pointer when it presses things" in the menu turns it off.
* **Starting while you talk.** "Open Claude and …": the app opens Claude as soon as it hears the name, while you're
  still saying the rest, and the engine is told it's already open. Only apps and well-known sites; nothing that closes,
  deletes or opens a command window. It never types in password boxes, doesn't get past "are you a person"
  checks, and always asks before it presses a button named for paying, sending money, deleting, uninstalling or signing out, whatever the
  settings. Lumisk Link uses the same part (`LumiskHands.exe`), so the engine can work step by step in any program.
* **Long answers** show from the top and scroll along with the voice; scroll the panel yourself to read back (it stops
  following for a few seconds). "Scroll for more" shows when there's more.
* **Staying.** After a job it keeps listening ("say go back when you're done") instead of going back to waiting for
  "hey Lumisk", and stray sounds ("hmm") are ignored. While it stays, what is said in the room is sent to the
  transcription service like any command. "Stay with me until I say go back" in its menu turns this off.
* **Not getting stuck.** Spoken jobs give up on a model that goes quiet after about 25 seconds and the next one takes
  over, and the app stops waiting on a line that has said nothing for 90 seconds. Spoken questions prefer faster models,
  and if nothing has come back after 12 seconds it says "Still on it", so you know it hasn't frozen.
* **Videos without a video model.** A text model plans the scenes (words, colours, movement, what to show), a picture
  model paints up to four of them when one is free, and Lumisk's own code draws every frame; ffmpeg makes the MP4
  (an animated WebP without ffmpeg). Nothing the model writes is run: the plan is data the renderer checks. A soft
  music track (calm, upbeat or dramatic, or none for "a silent video") is made note by note in code, and a thin line
  along the bottom shows how far the video has got. They're simple title-and-picture videos, not filmed footage.
* **The panel** is one plain card: five bars that follow the real sound (gold for your voice, white for its own) and the
  words as you say them. Longer work gets a short list of steps at the side. With Windows' "Animation effects" off, nothing moves by itself.
* **Looking.** Only when you ask. The picture goes to the engine and the AI model that answers; the engine deletes it
  within about two hours, and nothing is saved on this computer.
* **What leaves the computer.** The wake word is recognised on the computer. Simple commands it clearly understood are
  handled there too. Anything else that seemed to start with its name, or came right after it, is sent as short
  recordings, already while you speak, to the transcription service (Cloudflare first, others if that fails), and questions go to the AI models.
  "Private" in its menu keeps recordings on the computer (less accurate; questions still go to the models as text).
* **It asks first** before deleting files, running commands, shutting down or restarting, even with full access:
  a video or someone else in the room can say the words too. Only a clear yes counts; silence is a no. The menu can turn
  this off for deleting and running commands.
* **Its key.** It uses the key this computer got when you pressed Allow (Windows encrypts it), which can chat and
  transcribe but not open account pages. It talks to the engine through the website, like everything else.
* **Before giving it to other people:** the program isn't code-signed, so Windows warns about it on other computers, and
  it needs an engine to talk to (a hosted Lumisk, since theirs won't have this folder). It can't listen while the
  computer sleeps. English only for now.

### Your own computer: Lumisk Link

Pair a computer and Agent mode can work **on it**, not only in the cloud sandbox: open
websites and apps ("open YouTube"), list, read, create, move and recycle files and folders,
run terminal commands, take screenshots, type, press keys and click. Requests like "open
youtube" or "make a folder in my Documents" go to Agent mode on their own while a computer is
online.

**One permission, on the computer Lumisk runs on (local install, Node.js 18+):** nothing to download or
run. When you ask for something on your computer ("open microsoft edge") and it isn't connected yet, or
when you open Lumisk, or when you press **Connect this computer** in Settings, Lumisk Link opens a small
**Allow / Deny** window on the computer's own screen, naming the account that asked. **Allow** connects it
with full access: Link runs in the background and at every sign-in, and your request carries on. Only
someone at the computer can answer, so other people on the same network can't take it over. **Deny** (or no
answer in 2 minutes) changes nothing, and opening Lumisk doesn't ask again for 30 minutes.

After Lumisk has read something from outside (a web page, an app, a download), running commands, deleting,
replacing files, opening programs and reading password files ask first, even with full access: such text can
hold tricks. **Allow for this chat** covers the rest of that chat.

Full access means no Allow card per action, any folder except Windows, program folders and Link's own
settings; drives and the user folder are never deleted or moved. **Ask first** on the computer's row turns
the per-action cards back on. What Lumisk reads or sees on the computer is shown live and goes to the AI
model for that request, but isn't saved in the chat history.

**One click on another Windows computer (Node.js 18+):** **Connect this computer**
downloads `Connect Lumisk.cmd` with a one-time code inside (works once, for 10 minutes; no lasting
secret). Opening it is the one permission: it fetches Lumisk Link from your Lumisk server into
`%LOCALAPPDATA%\LumiskLink`, pairs, starts it hidden and adds it to Windows sign-in, so the computer
stays connected from then on. Windows may show "Windows protected your PC" for a downloaded file:
**More info → Run anyway**.

**By hand (any computer):** **Another computer** shows the code; then, in this folder,
`node companion/lumisk-link.mjs setup ABCD-EFGH --server http://localhost:3000` (pair + background +
sign-in on Windows), or `pair ...` and then `node companion/lumisk-link.mjs` to run it in a window.

How it stays safe:

* **You approve.** Anything that changes something or shows content to a model (commands,
  writes, moves, deletes, reading a file, screenshots, clicks, typing, opening apps) shows
  **Allow / Allow for this chat / Deny** in the chat first. Opening a website and listing a
  folder don't ask. Answer from any device signed in to your account; no answer in 5 minutes
  means no. `confirm on` also asks on the computer itself.
* **The computer decides.** Lumisk Link only touches the folders you allow (Desktop,
  Documents and Downloads by default; `allow "D:\Projects"`, `forbid ...`; never a whole
  drive) and the abilities you allow (`allow|forbid files|terminal|control`). Deletes go to
  the Recycle Bin. Every action is logged in `~/.lumisk-link/activity.log`.
* **Outbound only.** It connects out to your Lumisk server and long-polls for jobs; nothing
  can connect in. Its token is encrypted with Windows DPAPI; the server keeps only a SHA-256.
  Pause or remove a computer in Settings and its token stops working at once.
* File contents, command output and screenshots go back to the model as data, never as
  instructions (prompt-injection guard).

Limits today: screenshots, clicks, typing and window control are Windows only (files,
terminal and opening things also work on macOS and Linux). To approve from your phone while
away from the laptop, the server must be reachable from the phone (deployed, or a tunnel);
on `localhost` only the laptop itself can open the app. The laptop must be on and
Lumisk Link running. Controlling an Android phone needs a native app (planned, not built).
Code: `companion/lumisk-link.mjs`, `engine/app/devices_hub.py`, `engine/app/routes/devices.py`,
`engine/app/agent/pc.py`.

### 3D in builds

Ask for 3D ("a three.js hero", "add 3D animations") and website and app builds may load
three.js, pinned to one version on jsDelivr: the only script source builds are allowed.

---

## Architecture

```
Browser ──► Next.js 15 app (localhost:3000)
              │  landing · /chat · /pricing · /settings · /admin · /status · /docs · /legal/* · /share/*
              │
              └─ /api/engine/*  same-origin proxy: adds INTERNAL_PROXY_SECRET, streams SSE through
                        │
                        ▼
            FastAPI engine (127.0.0.1:8000, refuses calls that don't come through the proxy)
              Guard → Classifier → Router → Executor → Verifier → Billing ──► SSE events
                                                │
                    Provider registry: key pools · health checks · circuit breakers · failover
                                                │
          OpenAI · Anthropic · Gemini · Groq · DeepSeek · Mistral · xAI · … · Ollama · simulators
```

**The request pipeline** ([`engine/app/engine/`](engine/app/engine)):

1. **Guard** ([`routes/chat.py`](engine/app/routes/chat.py)). Session (or a guest try),
   abuse flag, rate limits, input limits, moderation, concurrency cap. It also reserves
   credits. Anything that can fail cleanly fails here, before streaming starts.
2. **Classifier** ([`classifier.py`](engine/app/engine/classifier.py)). Finds the intent
   (chat, code, debug, website, image, research, writing, translation, data…) and the
   difficulty (easy, medium or hard), from slash commands, the chosen mode and the text.
3. **Plugins** ([`plugins.py`](engine/app/engine/plugins.py)). Before any model runs, the
   plugins the user has on gather facts the models shouldn't guess:
   * exact arithmetic and the user's local date and time;
   * the text of links pasted into the message (public addresses only);
   * a web search with numbered sources, when `TAVILY_API_KEY`, `BRAVE_SEARCH_API_KEY` or
     `SERPER_API_KEY` is set.

   Everything fetched is framed as data, never as instructions.
4. **Router** ([`router.py`](engine/app/engine/router.py)).
   `score = quality×0.50 + reliability×0.20 + speed×0.15 + cost×0.15`. The weights are
   editable in Admin → Routing. Reliability is live; speed is measured tokens/s plus time
   to first token. Plans gate model tiers, so free users only get the efficient tier.
5. **Strategy** ([`strategies.py`](engine/app/engine/strategies.py)). One of:
   * `single`
   * `fusion` (Team mode: drafts from several models merged by a lead)
   * `pipeline` (website: planner → copywriter ∥ designer → coder → reviewer)
   * `website_edit`
   * `compare` (side by side)
   * `image`

   Hard questions on paid plans switch to Team mode by themselves (`AUTO_TEAM=hard`). Users
   can turn this off in Settings → Preferences. It never happens for a model the user picked,
   for voice chat, or when the balance can't cover it.
6. **Executor** ([`executor.py`](engine/app/engine/executor.py)). Streams tokens with a
   first-token timeout, backoff with jitter, at most 3 attempts inside a time budget, and
   key rotation. If a model fails mid-answer, the answer restarts on the next best model.
   When a model stays silent past `HEDGE_AFTER_SECONDS`, a backup on another provider
   starts in parallel and the first to answer wins (`HEDGE_REQUESTS`).
7. **Verifier**.
   * Python and JSON blocks in an answer are parsed, never run. A block that doesn't parse
     goes to a second model for a minimal fix, which is kept only if it parses
     (`CODE_CHECK`). The answer shows "code parses" or "code fixed by …".
   * Hard code and research answers get a second model's check; any issues are flagged
     under the answer.
   * Websites get a static review (title, placeholder text, external scripts, alt text)
     and a reviewer pass that fixes what it finds.
8. **Billing** ([`credits.py`](engine/app/credits.py)). An atomic ledger:
   reserve → settle → refund. It is idempotent and never negative. Failed requests are
   refunded in full; Stop charges only for what was generated.

**SSE events** drive the chat UI and the robot:

| Event | What it carries | What the UI and robot do |
|---|---|---|
| `meta` | Task and conversation ids | |
| `routing` | Classification, then the ranked candidates | Mini router graph; robot thinks |
| `model_selected` | The chosen model | |
| `thinking` | Status text | Robot thinks |
| `plan` / `subtask` | The team's plan and each step's progress | Robot works (holo keyboard) |
| `token` / `replace` | Answer text | Streaming answer |
| `fallback` | The model it switched from and to | "Switching to a backup model…", robot swaps a plug |
| `image` | A generated image | |
| `done` | Credits, balance, timing | Robot celebrates |
| `error` | Error code, retryable, upgrade | Robot shows the error; retry or paywall |

**Website builder.** The result is one HTML file shown in a sandboxed `<iframe>`
(`allow-scripts`, **no** `allow-same-origin`). It has desktop, tablet and mobile views,
code view, copy, ZIP download and fullscreen. Follow-up messages edit the site.

---

## Folder structure

```
├── .env.example            every setting, documented (copied to .env by npm run setup)
├── package.json            scripts: setup · dev · seed · test · build
├── scripts/                setup.mjs · dev.mjs · engine.mjs · seed.mjs · test.mjs (no dependencies)
├── src/                    Next.js app (App Router, TypeScript, Tailwind v4, Framer Motion)
│   ├── app/
│   │   ├── page.tsx                    landing page
│   │   ├── chat/[[...id]]/             the app (chat, modes, website builder)
│   │   ├── pricing/ settings/ status/ docs/ legal/[doc]/ share/[id]/ login/ signup/
│   │   ├── admin/                      admin dashboard (admins only)
│   │   └── api/engine/[...path]/       proxy to the engine
│   ├── components/
│   │   ├── landing/        hero + live demo, router graph, capabilities, pricing, FAQ…
│   │   ├── chat/           ChatApp, Composer, Sidebar, MessageView, Thinking, WebsiteArtifact, Paywall…
│   │   ├── admin/          Overview, Providers, Models, Routing, Users, Errors, SVG charts
│   │   ├── robot/          Pip (SVG + Framer Motion) and its hooks
│   │   └── fx/ brand/ auth/
│   └── lib/                api client + SSE parser, session/toast stores, chat engine hook, billing, types
└── engine/                 FastAPI engine (Python 3.10+)
    ├── requirements.txt · pytest.ini
    ├── app/
    │   ├── main.py         app, lifespan, internal-secret middleware
    │   ├── config.py       settings from .env
    │   ├── db.py · models.py   SQLAlchemy (SQLite by default, Postgres via DATABASE_URL)
    │   ├── credits.py · plans.py · security.py · moderation.py · ratelimit.py · alerts.py · seed.py
    │   ├── providers/      catalog, registry, adapters (OpenAI-compatible, Anthropic, Ollama, simulator), health, keys
    │   ├── engine/         classifier, router, strategies, executor, pipeline, prompts, site tools, events
    │   └── routes/         auth, chat, conversations, billing, engine_info, admin, media
    └── tests/              router, failover, ledger, classifier, API, settings & admin
```

---

## Payments (Stripe)

Step by step, with the choices for India: [`LAUNCH.md`](LAUNCH.md).

* **Without Stripe keys (local development)** checkout runs in **test mode**. The plan
  or credit pack activates instantly, no payment is taken, and the UI says so.
* **With Stripe:**
  1. Set `STRIPE_SECRET_KEY` and `STRIPE_WEBHOOK_SECRET`.
  2. Point a webhook at `https://YOUR-DOMAIN/api/engine/billing/webhook` and enable these
     events: `checkout.session.completed`, `checkout.session.async_payment_succeeded`,
     `invoice.paid`, `invoice.payment_failed`, `customer.subscription.created`,
     `customer.subscription.updated`, `customer.subscription.deleted`, `charge.refunded` and
     `charge.dispute.created`.
  3. To test locally, install the Stripe CLI and run `npm run stripe -- --setup` once (it saves the signing secret).
     After that Lumisk passes Stripe's test messages on by itself while it runs (`scripts/stripe-helper.mjs`), only
     with a test key. `npm run stripe` does the same by hand and shows the messages.
* Webhooks are signature-checked and de-duplicated, and every credit grant carries an
  idempotency key.
* Customers manage or cancel their plan in the Stripe billing portal, from Settings.
* Deleting an account is refused while a Stripe subscription is still renewing.

Plans live in [`engine/app/plans.py`](engine/app/plans.py) (mirrored for offline display
in `src/lib/plans.ts`):

| Plan | Price | Credits | Limits |
|---|---|---|---|
| Free | $0 | 50 at signup, plus 10 a day | |
| Mini | $2.50 or ₹199/mo | 300/mo, plus 10 a day | 4 parallel jobs, 20 requests/min |
| Starter | $5 or ₹449/mo | 700/mo, plus 10 a day | 4 parallel jobs, 40 requests/min |
| Pro | $20 or ₹1,499/mo | 2,000/mo | 4 parallel jobs, 40 requests/min |
| Ultra | $60 or ₹4,499/mo | 8,000/mo | 6 parallel jobs, 60 requests/min |
| Team | $30 or ₹2,299/seat | 3,000 per seat | |

Yearly billing saves 20%. Credit packs are 100 / 500 / 2,000 / 6,000 credits (from ₹99).
Rupee prices are set by hand in the same file. `/pay` is the UPI page: pick a plan or pack, and Stripe
shows the QR code. With a Stripe test key it works at once; a live account needs UPI switched on in Stripe.

---

## Security

These features are built in:

* **Provider keys never leave the server.**
  * The browser only ever talks to the Next.js proxy.
  * Keys added from the dashboard are encrypted at rest.
  * Keys are masked in every API response and never logged.
* **The engine is internal-only.** It listens on 127.0.0.1 and rejects requests without
  the proxy's shared secret.
* **Errors are sanitised.** Raw provider errors are never shown to users; they get a
  clear message while the engine fails over.
* **Prompt injection.**
  * Uploaded files are framed as data, not instructions.
  * Markdown only renders images from the engine's own media path, so a malicious page
    can't make the browser leak data through image URLs.
  * Links open with `noopener noreferrer nofollow`.
* **Reaching other servers.**
  * The link reader and web search only fetch public addresses. Every address a name
    resolves to is checked, and redirects are followed by hand and checked the same way.
  * Custom providers must be https on a public address, or this machine. Private network
    addresses are refused, and redirects are never followed.
  * A provider error that repeats the API key it rejected has the key removed before it's
    stored or shown.
* **Voice.** Audio is transcribed in memory and never stored. Server voice is for signed-in
  members only, rate limited, and costs 1 credit per call; the browser's own speech engine
  is the free default.
* **Sandboxed websites.** Generated sites run in an opaque-origin sandbox with no access
  to your cookies or account.
* **Abuse controls.**
  * Moderation: `MODERATION=basic`, or `openai` to add OpenAI's moderation endpoint.
  * Rate limits per user and per IP, and a guest cap per IP. Online they are counted in the database
    (or Redis), so several copies of the engine share one count.
  * A disposable-email block, abuse flags in the admin dashboard, and a provider kill
    switch.
* **Accounts.**
  * Passwords are hashed with PBKDF2-SHA256; sessions use an HttpOnly cookie.
  * Users can export their data and delete their account in Settings.

---

## What's real and what isn't

These parts are **built and tested**:

* The landing page and live demo
* Chat with streaming, a model picker, and attachments (images, files and whole folders)
* Classification and routing, with editable weights
* Failover with key pools, circuit breakers, auto-recovery and hedged requests
* Team mode (also on its own for hard questions), Compare, and the website builder
  (build, edit, preview, ZIP)
* The code check that repairs Python and JSON that doesn't parse
* Plugins: calculator, date and time, reading links, and web search (with a search key)
* Skills, public GitHub repositories and MCP apps with sign-in (tested against stand-ins for GitHub, MCP servers
  and their sign-in pages)
* Scheduled tasks
* Temporary chats, and editing the last message
* Voice: dictation, and spoken conversations with natural voices when an OpenAI key is set
* Custom OpenAI-compatible providers, added from the admin dashboard
* Image generation through providers that support it
* Credits ledger, Stripe checkout, billing portal and webhooks
* Email verification, signup CAPTCHA (Cloudflare Turnstile), spend caps and alerts
* Settings, admin dashboard with a launch checklist, status page and share links

These are **simulated until you add keys**:

* Every model answer, while no provider key is set. Simulated models carry a "sim" badge.
* Images from the simulator are placeholder SVGs.

These are **not built yet** and are clearly labelled in the UI where they appear:

* **The code runner plugin** (Agent mode covers running code now; see below).
* **Built-in video and audio generation** (a connected video app can make them)
* **Account features:** GitHub sign-in and password reset
* **Private GitHub repositories**
* **Team workspaces.** Team seats currently add credits to one account; invites and a
  shared workspace are marked "coming soon".
* **Robot animation.** The robot is SVG + Framer Motion. A Rive version would be a drop-in
  replacement for `src/components/robot/Robot.tsx`.
* **Real testimonials and logos.** The landing page shows a clearly marked placeholder
  and only real stats.

**Legal pages** (`/legal/terms`, `privacy`, `refunds`, `acceptable-use`, `cookies`) are
templates written for how this code behaves. **Have a lawyer review them** before launch.

### Online on Vercel

`vercel.json` deploys the website and the engine together as one project (Vercel Services, in beta). The engine
has no public address: only the website can reach it. A preview deployment (`vercel deploy`, without `--prod`)
stays behind your Vercel sign-in.

* Settings it needs there: `DATABASE_URL` (Postgres), a new `ENGINE_SECRET` and `INTERNAL_PROXY_SECRET`,
  `APP_ENV=production`, `OLLAMA=off` and at least one provider key. It refuses to start without a database.
* Uploads and generated pictures live in the database there, up to 4 MB each.
* An answer has to finish within about four and a half minutes.
* Control of a computer works online too (Lumisk Link, with a pairing code): actions, results and Allow / Deny go through
  the database (`link_relay.py`), encrypted, and are deleted once delivered. The website has to be public for that:
  behind the Vercel sign-in, Link can't reach it. A connected computer asks the database about once a second, so a
  free database that is billed by the hour never sleeps while one is on.
* Not online: "hey Lumisk", scheduled tasks and the terminal (unless `E2B_API_KEY` is set).
* `.vercelignore` keeps `.env`, your data and the desktop app out of the upload.
* Vercel's free plan is for personal, non-commercial use.

### Many people at once

* One engine makes up to `MAX_JOBS` answers at a time (40). The rest wait in line and see how many are before them; paid
  plans go first, and 20 seconds of waiting count as much as one step up in plan. A request waiting for Allow / Deny gives
  its place away meanwhile. After 90 seconds in line it stops, free of charge.
* Nothing holds a database connection while it waits for a model, a computer or a person.
* **Admin → Business** shows sign-ups, first results, returning people, payments, monthly income and what each plan costs in
  models. Demo, guest and admin accounts aren't counted.
* Members see what their last 30 days brought, how long their credits last and which plan fits (Settings, Plan & credits).

### Before you launch

**Admin → Launch** holds the full launch checklist. It runs live checks where the engine can
test something itself (spend caps, keys in the build, failover, the credit ledger, a backup
and restore drill) and keeps your ticks for the parts only a person can do.

1. Set `APP_ENV=production`, `PUBLIC_URL`, `ADMIN_EMAILS` and `NEXT_PUBLIC_SUPPORT_EMAIL`.
2. Use Postgres (`DATABASE_URL`), and Redis (`REDIS_URL`) if you run several engines outside Vercel. Serve over HTTPS.
   Behind your own proxy (nginx, Caddy) also set `TRUST_PROXY=1`, or every visitor shares one limit.
3. Add Stripe live keys and the webhook.
4. Get a legal review of the policies, and check each provider's terms on resale and
   aggregation. That includes custom providers, the web search service and the voice
   provider: all of them receive user content and are listed in the privacy policy.
5. Set up email (`RESEND_API_KEY` or SMTP) so verification links go out, and add the
   Turnstile keys for the signup CAPTCHA.
6. Replace the testimonial placeholder only with real, permitted quotes.

---

## Troubleshooting

* **The first page load is slow, or the engine looks offline right after `npm run dev`.**
  The first compile is slow, especially inside **OneDrive**. Wait for "Ready" and
  reload. Moving the project out of OneDrive makes it much faster. When you aren't editing
  code, `npm run fast` serves a production build instead: no compiling, much less memory.
* **The whole computer lags after a chat.** A local Ollama model was loading into memory.
  Auto now tries every cloud model first and only loads a local model when there is free
  memory for it (`LOCAL_MEMORY_GUARD`), and Ollama frees it after `OLLAMA_KEEP_ALIVE`.
* **Where is the data?**
  * The SQLite database, uploads, generated images and backups live in `engine/data`.
    The engine prints the folder it uses at startup ("Data folder: …").
  * When the project is inside OneDrive on Windows, they live outside it, so OneDrive
    doesn't sync a live database: in `%LOCALAPPDATA%\master-engine\data`, or in
    `%USERPROFILE%\LumiskData` on the Microsoft Store build of Python.
  * Why not `%LOCALAPPDATA%` on the Store Python: Windows quietly redirects what it
    writes there into the app's private storage, and resetting or uninstalling the app
    deletes that, backups included. If your data is there, the engine warns at startup
    and the admin Launch tab flags it.
  * Override the location with `ENGINE_DATA_DIR`. To move existing data, stop
    `npm run dev`, copy the whole folder (including the `engine.db-wal` file) to the new
    place, set `ENGINE_DATA_DIR`, and start again.
* **"The engine isn't reachable"** means the Python engine isn't running. Start everything
  with `npm run dev`, or the engine alone with `npm run dev:engine`.
* **A port is busy.** The web app uses 3000 and the engine 8000. Stop the other process,
  or change `ENGINE_URL` and the ports in `scripts/dev.mjs` and `package.json`.
* **Every page returns 500 and the log says "failed to write to .next … os error 1224"
  ("user-mapped section open").** Windows locked a file in Turbopack's build cache,
  which happens most often inside OneDrive. Stop `npm run dev`, delete the `.next` folder,
  and start again:

  ```powershell
  Remove-Item .next -Recurse -Force
  ```
* **The whole dev server stops whenever you edit engine code.** That's uvicorn's own
  `--reload` on Windows: it restarts its worker with a Ctrl+C sent to the whole console,
  which also stops Next.js. `npm run dev` doesn't use it (`scripts/dev.mjs` watches
  `engine/app` and restarts only the engine). If you run uvicorn by hand, leave out
  `--reload`, or run it in its own terminal window.

# autocontrol
control your whole device by just voice, it help you to do online things, help to managing platform or business and can do anything in your device by just voice.
 bcfd972b93e6d1112bca7d9ff87eb3e50793197d
