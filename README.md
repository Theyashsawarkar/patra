<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/banner-light.svg">
    <img alt="patra" src="assets/banner-dark.svg" width="560">
  </picture>
</p>

<!-- identity -->
<p align="center">
  <b>विद्या ददाति विनयं विनयाद्याति पात्रताम् ।<br>
  पात्रत्वाद्धनमाप्नोति धनाद्धर्मं ततः सुखम् ॥</b><br>
  <i>Knowledge gives humility, humility makes one a worthy vessel, and from that come wealth, right action and joy.</i><br>
  <sub>Hitopadeśa, Prastāvikā 6</sub>
</p>
<!-- /identity -->

<p align="center">
  <b>Docker containers, triage first: what needs you and why, stacks that fold, a live card; restart, stop, start, shell, logs.</b><br>
  Docker containers. A tool for <a href="https://github.com/Theyashsawarkar/vyom">Vyom</a>, keyboard-driven panels for Wayland.
</p>

<p align="center">
  <a href="https://github.com/Theyashsawarkar/patra/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Theyashsawarkar/patra/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/Theyashsawarkar/patra/releases"><img alt="Release" src="https://img.shields.io/github/v/release/Theyashsawarkar/patra?color=cba6f7&label=release"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-f5e0dc"></a>
  <a href="https://github.com/Theyashsawarkar/vyom"><img alt="Vyom 0.6+" src="https://img.shields.io/badge/vyom-0.6%2B-89b4fa"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-a6e3a1">
  <img alt="Wayland" src="https://img.shields.io/badge/wayland-layer--shell-94e2d5">
</p>

<!-- No screenshot: docker shows personal data (your own containers). -->

<p align="center">
  <img alt="patra: a strip of four tiles (3 need you, 5 running, 3 stopped, total CPU and memory), the three containers that need you with why, the stacks with trouble opened, the rest folded into pills, and the unhealthy one's live card with its chart, logs and actions" src="assets/screenshots/patra.webp" width="100%">
</p>
<p align="center"><sub>Screenshots use made-up demo containers.</sub></p>

> *Patra* (पात्र) is Sanskrit for "vessel": the vessels your apps run in: containers.

patra is docker containers for [Vyom](https://github.com/Theyashsawarkar/vyom): one keyboard-driven panel that opens instantly, with live data, a preview and a key for everything. It runs on any compositor with the layer-shell protocol (sway, Hyprland, river, niri, Wayfire, labwc…). In [Vayu](https://github.com/Theyashsawarkar/vayu), the desktop it was built for, it replaces docker-picker.py.

## Contents

- [Features](#features)
- [Install](#install)
- [Usage](#usage)
- [Configuration](#configuration)
- [Troubleshooting](#troubleshooting)
- [The Vyom family](#the-vyom-family)
- [Contributing](#contributing)
- [License](#license)

## Features

- **Triage first.** A strip of four tiles says the state of everything: how many containers **need you** and in which stacks (red), how many run and in how many stacks, how many are stopped (strays without a stack apart), and the total CPU (with its own line) and memory against the machine's.
- **Needs you** comes first, worst first: dead (exited with an error, killed), then crash-looping, then unhealthy, each with its stack and **why, in one line**: "exit 137 · out of memory (512M) · 6 min ago", "crash loop · 5× in 10 min · exit 1", "health check failing · 503 ×3"; the exit code or the restarts as a chip. The reasons come from Docker's inspect (exit code, OOMKilled, health-check log, restart count), asked only for the few containers that need it, and cached.
- **Stacks** (compose projects) with trouble come next, opened: a header with a dot per container in its state's colour, "2 of 4 OK" and the stack's CPU and memory; each row with its state and uptime, its first port, a live CPU line and figure, and memory against the container's limit. Stopped members of an open stack are one quiet line.
- **Healthy and stopped stacks fold into pills**, two to a line ("edge ●● 2/2 0.7% 65M", "no stack ●●● 3 stopped"), and when even the stacks with trouble don't fit they fold too, so the problems never scroll away: 40 containers in 9 stacks fit on one screen. `za` opens or folds one, `zR` opens all (the list then scrolls), `zM` folds all.
- **A live card** on the right, like the network panels': name, state and uptime; image:tag · stack · restarts; what's wrong in a sentence ("GET /healthz → 503, the last 3 checks"); big CPU and memory figures (with the limit) and the port; an area chart of the last two minutes; the last log lines in colour (ERROR red, WARN yellow, INFO green); the actions with their keys: **Restart** (`R`), **Logs** (`Enter`), **Shell** (`o`), **Stop** / **Start** (`x`), **Remove** a stopped one with `dd`, which asks first (`y` removes).
- `]t` / `[t` jump through the problems; `Space o p` opens the port in the browser.
- Colour only where it means something: red broken, yellow restarting, green fine, grey stopped, peach a container that stands out (over 20% CPU).
- Live and calm: read every 3 s **only while the panel shows** (nothing while it's closed or on another workspace), updated in place, so a refresh changes only the figures that changed. The charts keep what was sampled while Vyom runs, so a reopened panel shows its history at once (marked "while open" where the panel was closed). Docker is read through its socket (the Engine API) in Vyom's process, not by running `docker`; without access to the socket it runs the commands.
- **Vim keys** (Vyom 0.7): NORMAL and INSERT modes, counts, `Space` as the leader with a which-key strip, `?` for every key and `Space Space` for a palette of every action. Search (`/`: every word, any order, any case; name, image and stack), filter (`Space f`: running, stopped, the ones that need you) and sort (`Space s`: CPU, memory, name) together.
- Never wakes a stopped Docker daemon (it's often socket-activated): it says it's stopped instead.

## Install

### Requirements

- [Vyom](https://github.com/Theyashsawarkar/vyom) 0.7 or newer (Python 3.11+, PyGObject, GTK 4, [gtk4-layer-shell](https://github.com/wmww/gtk4-layer-shell), a Nerd Font)
- `docker`

### Install

```sh
git clone https://github.com/Theyashsawarkar/patra ~/.local/share/vyom/plugins/patra
vyom reload           # pick it up (or log out and in)
vyom patra            # open it; run it again to close
```

Give it a key in your compositor, e.g. sway:

```sh
bindsym $mod+<key> exec vyom patra
```

### Update and uninstall

```sh
git -C ~/.local/share/vyom/plugins/patra pull && vyom reload     # update
rm -rf ~/.local/share/vyom/plugins/patra && vyom reload          # uninstall
```

## Usage

Open it with `vyom patra` (or your key). It opens in NORMAL mode, where every letter is a key and typing changes nothing: `j` / `k` move, `Enter` follows the logs, `x` stops or starts, `dd` removes (it asks), `/` types a filter (INSERT mode; `Esc` goes back). `Space` is the leader: wait a moment after it and a strip shows what comes next.

<!-- KEYS (generated by scripts/keybinds.py from patra/vim.py) -->

Vyom's vim keys work too: `?` and `Space ?` list every key, `Space Space` is the palette, `q` closes, `Esc` steps back, `Space u f` is fullscreen, `Space r` refreshes, `j` / `k` move, `gg` / `G` jump, `/` searches.

**Normal mode (where it opens; `/` types a filter)**

| Key | Action |
|---|---|
| `Enter` | Follow the selected container's logs in a terminal (on a folded stack: open it) |
| `o` | Open a shell in the selected container |
| `x` | Stop the selected container, or start a stopped one |
| `R` | Restart the selected container |
| `d d` | Remove the selected stopped container (y confirms) |
| `y y` | Copy the container's name |
| `r` | Reload the list now |
| `] t` | Jump to the next container that needs you |
| `[ t` | Jump to the previous container that needs you |
| `z a` | Toggle the selected stack's fold (open a folded one, fold an open one) |
| `z R` | Open every stack (the list then scrolls) |
| `z M` | Fold every stack into pills |

**Leader (Space)**

| Key | Action |
|---|---|
| `Space c r` | Restart the selected container |
| `Space c s` | Stop the selected container, or start a stopped one |
| `Space c l` | Follow the selected container's logs in a terminal |
| `Space c h` | Open a shell in the selected container |
| `Space o t` | Open a shell in the selected container, in a terminal |
| `Space o p` | Open the selected container's port in the browser (localhost) |
| `Space y y` | Copy the container's name |
| `Space y i` | Copy the container's ID |
| `Space y p` | Copy the container's ports |
| `Space f r` | Show only running containers (again: show all) |
| `Space f s` | Show only stopped containers (again: show all) |
| `Space f t` | Show only the ones that need you (again: show all) |
| `Space f c` | Clear the filter: show every container |
| `Space s c` | Sort the containers by CPU (busiest first; again: the usual order) |
| `Space s m` | Sort the containers by memory (biggest first; again: the usual order) |
| `Space s n` | Sort the containers by name (A to Z; again: the usual order) |
| `Space d d` | Remove the selected stopped container (y confirms) |

Keys that moved in this release still say where they went:
`Ctrl+l` → `Enter`, `Ctrl+Backspace` → `d d`.

<!-- END KEYS -->

## Configuration

Everything is optional, in `~/.config/vyom/config.toml` under `[plugin.patra]`:

| Setting | Default | What it does |
|---|---|---|
| `terminal` | $TERMINAL, else kitty/foot/alacritty/wezterm | Terminal for logs and shells |

Run `vyom reload` after editing.

## Troubleshooting

- **Nothing opens.** `vyom list` shows every installed tool, and why one is skipped (a missing requirement, or a Vyom that's too old).
- **It opened, then something failed.** Look for a `Traceback` in the daemon's log, `journalctl --user -u vyom -u vyom-daemon -b` (without systemd: `~/.local/state/vyom/daemon.log`), and [open an issue](https://github.com/Theyashsawarkar/patra/issues/new/choose) with it.
- **No blur or rounded corners.** That's the compositor: on SwayFX, add `layer_effects "vyom" { blur enable; corner_radius 20; shadows enable }`.

## The Vyom family

Each tool is its own repository, so you install only the ones you want:

| Tool | | What it does |
|---|---|---|
| [dvara](https://github.com/Theyashsawarkar/dvara) | द्वार, gateway | The app launcher |
| [ganit](https://github.com/Theyashsawarkar/ganit) | गणित, mathematics | The calculator and converter |
| [smriti](https://github.com/Theyashsawarkar/smriti) | स्मृति, memory | Clipboard history |
| [bhava](https://github.com/Theyashsawarkar/bhava) | भाव, feeling, emotion | The emoji picker |
| [tarang](https://github.com/Theyashsawarkar/tarang) | तरंग, wave | Wi‑Fi and the hotspot |
| [setu](https://github.com/Theyashsawarkar/setu) | सेतु, bridge | Bluetooth |
| [doot](https://github.com/Theyashsawarkar/doot) | दूत, messenger | Your phone, through KDE Connect (retired from Vayu: [ekatva](https://ekatva.theyashsawarkar.dev/) does this now)
| [patra](https://github.com/Theyashsawarkar/patra) (this one) | पात्र, vessel | Docker containers |
| [akashvani](https://github.com/Theyashsawarkar/akashvani) | आकाशवाणी, voice from the sky | Notifications |
| [raga](https://github.com/Theyashsawarkar/raga) | राग, melody | YouTube music and video (retired from Vayu: [nāda](https://nada.theyashsawarkar.dev/) and [drishya](https://drishya.theyashsawarkar.dev/) play YouTube now)
| [mudra](https://github.com/Theyashsawarkar/mudra) | मुद्रा, gesture | Keybinding search |
| [urja](https://github.com/Theyashsawarkar/urja) | ऊर्जा, energy | The battery at a glance |
| [vishram](https://github.com/Theyashsawarkar/vishram) | विश्राम, rest | The power menu |
| [kendra](https://github.com/Theyashsawarkar/kendra) | केन्द्र, centre | Quick settings |

## Contributing

Bug reports, ideas and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md) for the development setup and the few rules every tool follows, and [CHANGELOG.md](CHANGELOG.md) for what changed in each release. Please report security issues privately ([SECURITY.md](SECURITY.md)).

## License

[MIT](LICENSE).
