# TridaPad for GitHub Copilot

Build TridaPad dashboards, charts and alerts with GitHub Copilot. Describe what you need in TridaPad's GitHub Copilot panel, and GitHub Copilot CLI builds it on your computer, under your own Copilot plan. When the dashboard is ready, its link appears in the panel.

## What you need

- GitHub Copilot CLI, signed in:

  ```bash
  curl -fsSL https://gh.io/copilot-install | bash
  copilot login
  ```

  Homebrew (`brew install --cask copilot-cli`) and npm (`npm install -g @github/copilot`) work too.

- A GitHub Copilot plan. On Copilot Business or Enterprise, your GitHub admin must allow **Copilot CLI** and **MCP servers in Copilot** in your organization's Copilot policies. If MCP servers are limited to a registry, the TridaPad MCP server must be on its allowlist.
- Python 3.9 or later, on macOS, Linux or WSL
- Your TridaPad API key (TridaPad: your profile page)
- GitHub Copilot turned on in your TridaPad (an admin does this in **Settings → GitHub Copilot**)

## Connect

In TridaPad, open the GitHub Copilot panel and click **Set up GitHub Copilot**. It shows one command with your TridaPad's addresses filled in, like this:

```bash
curl -fsSL https://raw.githubusercontent.com/tridalabs/tridapad-copilot/main/tridapad-copilot.py \
  | python3 - --tridapad https://tridapad.example.com --mcp https://mcp.example.com/mcp
```

Run it in a terminal and paste your API key when it asks. It:

1. checks the key with TridaPad, and asks again if it isn't accepted
2. saves the TridaPad connection in `~/.copilot/mcp-config.json`, keeping any other servers there, readable only by you
3. adds the TridaPad skills to `~/.copilot/skills` (`tridapad-build-dashboard` and the others in [`skills/`](skills))
4. waits for the requests you send from TridaPad's GitHub Copilot panel: the dot above the panel's message box turns green

Keep the window open while you use the panel, and press Ctrl+C to stop. Next time, run the same command: it uses the saved connection and doesn't ask for your key.

If you set `COPILOT_HOME`, the connection and skills go in that folder instead of `~/.copilot`.

## What Copilot may do

Each request runs in Copilot in the background, in `~/.tridapad/copilot-runner`, with the TridaPad tools only: no shell commands, no file changes, no web access and none of Copilot's built-in MCP servers. Copilot acts in TridaPad with your API key, so it can see and change only what you can. Its work counts toward your Copilot plan's premium requests.

## Skills

| Skill | Use it to |
|---|---|
| `build-dashboard` | Build a dashboard, chart, counter or table |
| `answer-data-question` | Get an answer from your data, or write, fix and save a SQL query |
| `explore-data` | See what data you have and find trends or anomalies |
| `change-dashboard` | Change, fix, rearrange, share or copy something already built |
| `set-up-alert` | Get notified when a value crosses a threshold |

## Remove

Delete the `tridapad-*` folders in `~/.copilot/skills`, the `tridapad` entry in `~/.copilot/mcp-config.json`, and `~/.tridapad/copilot-runner`.

## Development

Run the script from a copy of this repository to use its own `skills/` folder:

```bash
python3 tridapad-copilot.py --tridapad http://localhost:5008 --mcp http://localhost:8090/mcp
```

Tests, with no Copilot account and no network:

```bash
python3 -m unittest discover -s tests -p "test_*.py"
```
