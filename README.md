# ZENLO

**A map and memory for your software project.** ZENLO reads your code, draws a map
of what connects to what, and answers questions for you or your AI assistant.
It **never edits your code** - you (or your AI) make the changes, ZENLO shows the way.

Think of it as **Google Maps for a codebase**: where things are, how they connect,
which roads lead to a file, and what will be affected if you dig up one road.

- Works **offline** - no account, no API key, no AI model required.
- Runs on **Windows** as a desktop app, and as a command-line tool.
- Keeps its data in each project's own `.zenlo/` folder (never uploaded anywhere).

## Screenshots

**The map** - every file, class, function, import and call, offline:

![ZENLO project map](screenshots/1-zenlo-map.png)

**Another project** - the same engine on a different codebase:

![Zendex project map](screenshots/2-zendex-map.png)

**Focus on one function** - its callers, tests and provenance in the details panel:

![One function focused with its details](screenshots/3-zenlo-focus.png)

**Memory linked to code** - approved notes appear as diamonds next to what they describe:

![Memory records linked to code](screenshots/4-memory-links.png)

---

## Two ways to start

### Way 1 - Easiest: use the ready-made app (nothing to install)

1. Open the **Releases** page of this repository (on the right side of the GitHub page).
2. Download **`Zenlo.zip`**.
3. **Extract** the zip anywhere, for example `C:\Apps\Zenlo`.
4. Double-click **`Zenlo.exe`**.
   Keep `zenlo-engine.exe` in the same folder - it is the engine the app talks to.
5. Click **Add project**, pick the folder with your code, and wait a moment while it scans.
6. Click the project to see its map. Use **Links** to show connections and **Fit** to see everything.

That's it - you are using ZENLO.

> If Windows says *"Windows protected your PC"*, click **More info → Run anyway**.
> That happens because the app is not code-signed yet; it is not a virus warning.

### Way 2 - From the source code (for developers)

You need **Python 3.12 or newer**.

```powershell
git clone https://github.com/<your-username>/zenlo.git
cd zenlo

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .

zenlo init . --name "My Project"
zenlo scan .
zenlo controls
```

`zenlo controls` prints everything you can do next (rescan, watch, git hooks,
health check, memory review, AI-tool setup) in one list.

TypeScript/JavaScript path aliases (`@/lib/m`) are read from each project's
`tsconfig.json`/`jsconfig.json` (including `extends` of relative configs). A
changed `tsconfig`/`jsconfig` file triggers a full rescan automatically; if your
aliases live in a base config with another name, run `zenlo scan . --full` after
editing it.

To build the **desktop app** from source you also need Node.js and the Rust
toolchain, then:

```powershell
powershell -ExecutionPolicy Bypass -File .\desktop\build.ps1
```

The result is `desktop\release\Zenlo\Zenlo.exe` (and an installer).

---

## What can it do?

| You want to... | Use |
|---|---|
| See the project as a picture | the desktop app, or `zenlo export .` |
| Ask "who calls this?" | `zenlo query callers <name>` or the AI `impact` tool |
| Know what breaks before editing | `zenlo query plan <name>` or the AI `plan_edit` tool |
| Check an edit afterwards | `verify_edit` over MCP, or `zenlo doctor` |
| Find a way from A to B | `zenlo query path A B` |
| Understand a new project | `zenlo onboard` |
| Remember a decision or task | `zenlo memory add ...` (you confirm; AI can record and correct findings) |
| Keep the map fresh | `zenlo watch .` or `zenlo hook install` |
| Connect an AI assistant | `zenlo mcp --print-config` |

ZENLO only **guides**: every answer points at real files, lines and connections.
It never changes your code. An AI can record findings (labelled *AI finding*),
correct its own unconfirmed ones and dispute others; only you can confirm,
reject or delete memory.

**Secrets:** text stored in project memory and source snippets ZENLO returns are passed through
best-effort redaction (common key/token patterns and `password is ...` style leaks are masked).
This cannot detect every secret, so do not rely on it alone. Databases created before redaction
existed keep their old text until those items are updated — rotate any secret that was stored.

---

## Requirements

- **Windows 10 or 11** for the desktop app (WebView2, which Windows already has).
- **Nothing else** to run the released app.
- **Python 3.12+** only if you run from source.
- Node.js + Rust only if you rebuild the desktop shell.

## License

MIT - see [LICENSE](LICENSE).
