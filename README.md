<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/wordmark-dark.svg">
    <img alt="ftpstalker" src="docs/assets/wordmark.svg" width="397">
  </picture>
</h1>

<p align="center">
  <a href="docs/CHANGELOG.md"><img alt="Version" src="https://img.shields.io/github/v/release/jaimealekos/ftpstalker"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green"></a>
  <img alt="Platform" src="https://img.shields.io/badge/platform-Linux%20%7C%20macOS-lightgrey">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.8%2B-3776ab">
</p>

<p align="center"><strong><!-- SINOPSIS_PROGRAMA -->Change monitor for FTP servers<!-- /SINOPSIS_PROGRAMA --></strong></p>

<p align="center"><!-- DESARROLLO_PROGRAMA -->Scans each server on a schedule and compares the listing with the&nbsp;previous&nbsp;one.<br>A web panel shows which files appeared, disappeared&nbsp;or&nbsp;changed. Keeps the history<br>of every file and compares any&nbsp;two&nbsp;dates. Needs only Python. The panel is&nbsp;in&nbsp;Spanish.<!-- /DESARROLLO_PROGRAMA --></p>

<p align="center"><a href="https://github.com/jaimealekos/ftpstalker/releases/latest"><strong>Latest version</strong></a>: one command installs it, without root. <a href="docs/README.es.md">Manual&nbsp;en&nbsp;español</a>.</p>

![Changes found in each scan of a server](docs/screenshots/01-timeline.png)

## Features

- **Timeline.** Changes of each scan, grouped by folder: new, deleted and modified files, with size before and after.
- **Explorer.** The listing of any stored snapshot, folder by folder, with the history of each file.
- **Comparison.** Differences between any two stored snapshots of a server.
- **Schedule.** Every N minutes, hours, days, weeks or months from a start date, on the chosen days of the week.
- **Alerts.** By email, Telegram, ntfy, webhook or a bell in the panel. Each rule sets servers, kind of change, name and folder filters, minimum number of changes and importance. It can also warn when a server fails several times in a row and when it recovers. A rule is tried against the last 30 days of history before saving it. A server can have its own alerts or be muted.
- **Encryption.** Plain FTP, explicit FTPS and implicit FTPS. The connection is tested before saving the server.

| Servers | Explorer and file history |
|---|---|
| ![Servers](docs/screenshots/02-servers.png) | ![Explorer and file history](docs/screenshots/03-explorer.png) |
| **Snapshot comparison** | **Alert rules** |
| ![Snapshot comparison](docs/screenshots/04-compare.png) | ![Alert rules](docs/screenshots/05-alerts.png) |

## Requirements

- Linux or macOS with Python 3.8 or newer. No other packages.
- Alerts need Python 3.12 or newer. With an older one, the rest of the program works and alerts are off.
- `curl` and `tar` for the installer.

## Installation

```sh
curl -fsSL https://raw.githubusercontent.com/jaimealekos/ftpstalker/main/app/install.sh | sh
```

It puts the program in `~/.local/share/ftpstalker` and the `ftpstalker` command in `~/.local/bin`. The same command updates it and keeps the data.

From a clone:

```sh
git clone https://github.com/jaimealekos/ftpstalker.git
cd ftpstalker/app
python3 ftpstalker.py
```

To uninstall, delete the program and the command. The first folder also holds the history:

```sh
rm -rf ~/.local/share/ftpstalker ~/.local/bin/ftpstalker
```

## Usage

1. Run `ftpstalker` and open `http://127.0.0.1:9104`.
2. Create the administrator account. The password has at least 8 characters. Until it exists, whoever opens the panel first can create it: do this before opening the panel to the network.
3. Click **añadir servidor** (add server) and fill in name, host, encryption, path and schedule. **Probar conexión** (test connection) shows whether the server answers, whether it negotiates TLS and what its root contains.
4. The first scan stores the reference snapshot. Changes appear from the second one on.
5. For alerts, turn on a channel in **Ajustes → Notificaciones** and choose what to be told about in **Avisos generales** or, server by server, in **Avisos de cada servidor**.

## Command line

```sh
ftpstalker [address] [port] [data folder]
```

| Argument | Default | Effect |
|---|---|---|
| address | `127.0.0.1` | IP the panel listens on. `0.0.0.0` opens it to the network |
| port | `9104` | port of the panel |
| data folder | `data` | where the database is kept, relative to the program folder with the installed command and to the current one from a clone |

The panel accepts requests by IP, by `localhost` and by names that resolve to the machine. Any other name (a domain, a proxy) goes in `FTPSTALKER_HOSTS`, separated by commas; without it, the panel answers "the name X is not this server":

```sh
FTPSTALKER_HOSTS="panel.example.com,nas.example.com" ftpstalker 0.0.0.0 9104
```

The panel speaks HTTP without encryption. Outside a trusted network, put a proxy with HTTPS in front.

To start it on boot: [`ftpstalker.service`](app/deploy/ftpstalker.service) for systemd and [`ftpstalker.sh`](app/deploy/ftpstalker.sh) for Synology DSM. Both have the user and the paths to edit.

## Encryption modes

| Mode | Connection | Default port |
|---|---|---|
| Plain | FTP without encryption | 21 |
| Explicit FTPS | connects in the clear and negotiates TLS with `AUTH TLS` | 21 |
| Implicit FTPS | TLS from the first byte | 990 |
| Auto | tries explicit TLS; if the server does not support it, continues without encryption | 21 |

Certificates are not verified unless the server's checkbox is ticked. Access is anonymous unless a username is set.

## Schedule

- A firing that falls on an unticked day is skipped, not moved.
- A monthly schedule that starts on the 31st runs on the last day of shorter months.
- If the machine was off at the time of a scan, it is done once on startup and marked as recovered.
- Up to three servers are scanned at the same time.

## History

- Changes are never deleted. Snapshots are: the latest 90 per server are kept, configurable in **Ajustes**; 0 keeps them all.
- A scan without changes does not store a new snapshot.
- If a folder that was in the previous snapshot cannot be listed, the whole scan is discarded and marked as an error, so that its files are not recorded as deleted.
- Limits per server: 500,000 entries and 25 levels of folders. A listing that exceeds the first is discarded.
- Everything is in the data folder. To back it up, stop the program and copy the folder.

## Privacy

The program connects to the FTP servers added to it and to the alert channels turned on: the mail server, `api.telegram.org`, `ntfy.sh` or another ntfy server, or the webhook address. Nothing else leaves the machine.

FTP passwords are stored unencrypted in the database, in a file that only its owner can read.

## License

[MIT](LICENSE). The Geist and Geist Mono fonts are under the [SIL Open Font License 1.1](app/web/fonts/OFL-Geist.txt).
