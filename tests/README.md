# Chui-Mui tests

Headless checks you can run any time from the project root. They use a
throwaway data folder and a stubbed model, so your chats are never touched
and Ollama does not need to be running.

| Command | Checks |
|---|---|
| `python tests/layout_matrix.py .` | Every page and the open sidebar at 100 / 125 / 150 % scaling, normal and +15 % fonts, at each breakpoint plus a 40 px width sweep: no clipped text, squeezed rows or widgets past their parent / the window edge; page scrollers reach the edges; Home never scrolls; the minimum size holds. (~5 min) |
| `python tests/test_sidebar.py .` | Sidebar behaviour: menu, More, Recents (every chat), header search, chat options, highlights, saved state, top bar, Ctrl+K. |
| `python tests/test_core.py .` | Batch 5 core, no Qt: no Qt/print in `app/`, schema + upgrade from Chui-Mui 4.3 data (with backup), failed-migration rollback, integrity (cascade, constraints, trigger, threads), device-token hashing, Ollama client against a stub server (every typed error), capabilities, logging. |
| `python tests/test_conversation.py .` | Batch 6 engine, no Qt: budget maths and guard states, per-chat window stamping, send flow, rolling and slot compaction, failed-summary safety, reset, new-chat seed, one-operation-per-chat gate, image policy and store. |
| `python tests/test_settings.py .` | Batch 9: settings store (validation, persistence, damaged files, ratios) and the Settings page (edit, save bar, background model list, connection test, live apply). |
| `python tests/test_bridge.py .` | Batch 10: pairing (code lifecycle, hashing), the phone API (auth, chats, send, errors), the one-model-call lock, the on/off server on a real port, and the Settings > Connections card. |
| `python tests/test_bridge_network.py .` | Batch 10.1: discovery beacon, hotspot service (with a stand-in for Windows), connection mode and its endpoints, and the mode/hotspot controls on the Connections card. |
| `python tests/test_agent.py .` | Batch 11: tools and their arguments, allowed folders (including escape attempts), approvals, the agent loop (limits, errors, Stop), the engine link, the phone never using tools, and the Agent card plus chat approval/Stop. |
| `python tests/test_batch131.py .` | Batch 13.1: live messages slide in (and history doesn't), scroll-follow rules, quick-succession, the animated thinking bubble and its swap to the reply. |
| `python tests/test_batch132.py .` | Batch 13.2: no QPainter/effect warnings while messages slide, the spring-style send slide (not front-loaded, overshoots and settles), the thinking bubble surviving chat/page switches, and the bridge's per-chat `busy` flag. |
| `python tests/test_batch14.py .` | Batch 14: allowed apps list, the safety rules (no shells or scripts, system folders, file types), open/print tools with a fake system (default and named printer, copies, honest "sent to queue" wording, approval summaries showing the real action), non-Windows refusal, the Apps page and the animated rows. |
| `python tests/test_batch15.py .` | Batch 15: Excel and Word templates (real openpyxl/python-docx files: cells, table rows, split placeholders, risky formulas written as text, numbered copies, overwrite = dangerous + backup), media keys and Spotify link checks, the asking switches, job-card events from a real agent run (waiting/running/done/denied/failed), the always-ask rule for replacing files, the AI tools and templates, the job card and chat view, and the Apps page. |
| `python tests/test_batch13.py .` | Batch 13: Settings label alignment, the gear spin, the chat header (Ollama line, context pill) and the thinking bubble staying last. |
| `python tests/test_ollama_opener.py .` | Batch 12: the Ollama launcher (what it starts on Windows/macOS/Linux, never starts twice, never touches a remote Ollama), the no-models / no-model-chosen messages, the autostart setting, the bridge `/status` fields, and the Open Ollama row on the Settings card. |
| `python tests/test_batch8.py .` | Batch 8: Vaartaa import (UTC, markers, images, hashed tokens, rollback, no duplicates), pins panel, sidebar More/Less. |
| `python tests/test_chat_module.py .` | Batch 7: attach flow (refusal, chip, send), image thumbnails live and after reopening, pinned facts. |
| `python tests/test_batch43.py .` | Batch 4.3: she is always visible and whole (and full size when there is room), sidebar glide and reversal, sliding highlight pill, themed chat options menu, chat title bar and its joint with the sidebar. Runs with animations on. |
| `python tests/test_shell.py .` | Responsive shell under a simulated dark-mode palette: docked sidebar, breakpoints, icon rail and collapse, minimum size, edge-to-edge pages, floating top bar and composer, Home fit, card scrolling, sidebar fade, themed dialogs and 4.5:1 text contrast. |

Both print a summary and exit non-zero on failure.
