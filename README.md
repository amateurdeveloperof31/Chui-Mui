<div align="center">

# 🐾 Chui-Mui

**An offline AI assistant for your Windows desktop.**
It chats, remembers, and works with your apps and files, and it asks before it touches anything.

<p>
  <img alt="Python" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white">
  <img alt="PySide6" src="https://img.shields.io/badge/UI-PySide6%20(Qt%206)-41CD52?logo=qt&logoColor=white">
  <img alt="Ollama" src="https://img.shields.io/badge/Model-Ollama%20(local)-000000?logo=ollama&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/Phone%20bridge-FastAPI-009688?logo=fastapi&logoColor=white">
  <img alt="SQLite" src="https://img.shields.io/badge/Storage-SQLite-003B57?logo=sqlite&logoColor=white">
  <img alt="Platform" src="https://img.shields.io/badge/Platform-Windows-0078D6?logo=windows&logoColor=white">
  <img alt="Status" src="https://img.shields.io/badge/Status-Active%20development-orange">
    <img alt="License" src="https://img.shields.io/badge/License-MIT-yellow">
</p>

<p>
  <a href="#-features">Features</a> •
  <a href="#-quick-start">Quick start</a> •
  <a href="#-how-it-works">How it works</a> •
  <a href="#-configuration">Configuration</a> •
  <a href="#-roadmap">Roadmap</a>
</p>

<!-- Add a screenshot at docs/screenshots/chat.png and it shows here -->
<img src="docs/screenshots/chat.png" alt="Chui-Mui chat" width="820">

</div>

---

## ✨ Why Chui-Mui

> **No cloud. No account. No data leaving your PC.**
> Chui-Mui runs on a model on your own machine through [Ollama](https://ollama.com).
> The model decides what to do; the code keeps it safe.

- 🔒 **Private by design**: chats, memory and files stay on your computer.
- 🧠 **An assistant, not a macro tool**: you speak normally and the AI works out what you mean.
- 🛡️ **Asks first**: allowed folders, approval cards, backups before edits, and a global **Stop** key.
- 📱 **Phone companion**: chat with your desktop from Android over Wi-Fi or its own hotspot.

---

## 🚀 Features

<table>
<tr>
<td width="50%" valign="top">

### 💬 Chat
- Multiple chats with history, search, rename and delete
- Long-chat memory: a rolling summary, or separate slots with **Continue in a new chat**
- Pinned facts per chat
- Image attachments (with a vision model)
- Live Ollama status, plus a one-click **Turn it on** card

</td>
<td width="50%" valign="top">

### 🤖 Agent (tools)
- Open apps, files and folders, or a file in a chosen app
- Find files by name across allowed folders
- Read, edit and fill **Word** and **Excel** files in place, with a backup
- Read PDFs and text files
- Print with page range, colour, fit and orientation
- Media keys and Spotify links

</td>
</tr>
<tr>
<td valign="top">

### 🛡️ Safety
- Works only inside folders you allow
- Approval cards for opening, printing, editing and media
- Risk levels (read, change, dangerous) decided in code
- No shells, no scripts, no system folders
- **Ctrl + Alt + Esc** stops the agent anywhere

</td>
<td valign="top">

### 🖥️ Desktop app
- Soft neumorphic UI with smooth motion
- Responsive layout with an icon-rail sidebar
- Job cards in chat show every action and how it ended
- Settings that save and apply live
- Import from Vaartaa

</td>
</tr>
</table>

---

## ⚡ Quick start

### 1. Requirements

| | |
|---|---|
| **OS** | Windows 10/11 (chat works elsewhere; the app tools are Windows-only) |
| **Python** | 3.10 or newer |
| **Ollama** | installed, with at least one model pulled |
| **Optional** | Microsoft Office (recalculating formulas, PDF export) or LibreOffice |

### 2. Install

```powershell
git clone https://github.com/<your-username>/chui-mui.git
cd chui-mui

python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Pick a model

```powershell
ollama pull gemma3:4b          # any chat model works
copy .env.example .env         # then set OLLAMA_MODEL in .env
```

> 💡 For the agent, use a model that supports **tool calling**. Chui-Mui checks and tells you if yours can't.

### 4. Run

```powershell
python main.py
```

---

## 🧩 How it works

```mermaid
flowchart LR
    U([You]) --> UI[Desktop UI<br/>PySide6]
    P([Phone app]) -->|Wi-Fi / hotspot| B[Bridge<br/>FastAPI]
    B --> C
    UI --> C[Conversation engine<br/>memory · budgets · guards]
    C -->|chat| O[(Ollama<br/>local model)]
    C -->|needs a tool| A[Agent loop]
    A --> O
    A --> T{{Tools}}
    T --> S[Safety layer<br/>folders · approvals · backups]
    S --> W[Windows<br/>apps · files · printers · media]
    C --> D[(SQLite<br/>chats · memory · jobs)]
```

| Layer | Folder | Role |
|---|---|---|
| UI shell | `ui/` | Window, sidebar, chat view, components, motion |
| Modules | `modules/` | Pages: Home, Chat, Apps, Settings |
| Engine | `app/conversation/` | Sending, context budget, summaries, memory |
| Agent | `app/agent/` | Tool loop, approvals, finder, allowed folders |
| Apps & documents | `app/apps/` | Word/Excel/PDF, printing, media, Office conversion |
| Storage | `app/memory/` | SQLite repositories and migrations |
| Phone bridge | `app/bridge/`, `app/api/` | Pairing, discovery, hotspot, phone API |
| Services | `app/services/` | Ollama client and launcher |

---

## ⚙️ Configuration

Settings live in **Settings** inside the app. `.env` holds the starting defaults.

| Key | Default | What it does |
|---|---|---|
| `OLLAMA_MODEL` | — | **Required.** The model to chat with |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Where Ollama runs |
| `OLLAMA_AUTOSTART` | `false` | Open Ollama when Chui-Mui starts |
| `OLLAMA_CONTEXT_WINDOW` | `8192` | Tokens the model sees, for new chats |
| `OLLAMA_TEMPERATURE` | `0.7` | Creativity |
| `CHUI_MEMORY_MODE` | `rolling` | `rolling` summary or `slots` |
| `CHUI_DATA_DIR` | `data` | Where chats, settings and logs are kept |

See [`.env.example`](.env.example) for the full list.

> 🗂️ Everything personal is kept in `data/`, which is never committed.

---

## 🧪 Tests

Headless checks with a stubbed model, so you need no Ollama and your chats are never touched:

```powershell
python tests/test_core.py .
python tests/test_conversation.py .
python tests/test_sidebar.py .
```

The full list is in [`tests/README.md`](tests/README.md).

---

## 🗺️ Roadmap

- [x] Chat, memory, pinned facts, image attachments
- [x] Phone companion with pairing, discovery and hotspot
- [x] Agent with allowed folders, approvals and Stop
- [x] Apps: open, find, print, media, Word/Excel/PDF
- [x] Ollama wake-up card
- [ ] Multi-agent setup: Interpreter → Conductor → specialists
- [ ] Roleplay agents: Actor, Director, Keeper
- [ ] Voice input and spoken replies
- [ ] Screen understanding with a vision model
- [ ] Phone: streaming replies, QR pairing, approvals on the phone

---

## 📁 Project structure

```
chui-mui/
├── main.py                 # entry point
├── app/                    # core logic (no Qt)
│   ├── agent/              # tool loop, approvals, finder
│   ├── apps/               # documents, printing, media, Office
│   ├── conversation/       # engine, memory, budgets
│   ├── memory/             # SQLite + migrations
│   ├── bridge/  api/       # phone connection
│   └── services/           # Ollama client + launcher
├── modules/                # pages: home, chat, apps, settings
├── ui/                     # shell, components, styles, workers
├── tests/                  # headless test scripts
├── docs/specs/             # design specs
└── production_log/         # build notes for each batch
```

---

## 🤝 Contributing

This is a personal project in active development. Issues and ideas are welcome.
Please open an issue before a large pull request.

## 📄 License

Released under the [MIT License](LICENSE).

<div align="center">
<sub>Made for people who'd rather their assistant lived on their own machine. 🐾</sub>
</div>
