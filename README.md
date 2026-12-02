<div align="center">

# 🎄 jsg-adventskalender

**Get an email as soon as one of your tickets wins in the
[JSG-Förderverein Adventskalender](https://www.jsg-nv.de/foerderverein/adventskalender/).**

[![CI](https://github.com/lucahls/jsg-adventskalender/actions/workflows/ci.yml/badge.svg)](https://github.com/lucahls/jsg-adventskalender/actions/workflows/ci.yml)
[![Python 3.13+](https://img.shields.io/badge/python-3.13%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

</div>

> [!IMPORTANT]
> Unofficial hobby project, not affiliated with the JSG-Förderverein or the Julius-Stursberg-Gymnasium.
> No guarantee that every win is noticed: the official winner list is what counts.

## Features

- **Win mails** for any number of tickets, each with its own recipients, plus a recap after December 24th.
- **Tickets added mid-season** are checked against all days published so far.
- **Runs for years:** a reminder every December 1st to enter the new numbers, and a mail to the admin when
  something breaks.

<details>
<summary>Example win mail</summary>

```text
Subject: 🎄 Gewonnen! Los 2564: JSG-Adventskalender, 5. Dezember

Hallo Max,

dein Los 2564 hat beim JSG-Adventskalender am 5. Dezember gewonnen:

  1 Gutschein 20,-€
  Sponsor: Bäckerei Beispiel

Bitte zu den veröffentlichten Abholzeiten in der Schule abholen.

Alle Gewinne des Tages:
  2564  1 Gutschein 20,-€ (Bäckerei Beispiel)
   817  1 Kinogutschein (Kino am Markt)
  ...

Quelle: https://www.jsg-nv.de/foerderverein/adventskalender/2026/5.html
(Alle Angaben ohne Gewähr.)
```

</details>

## Quick start

You need [uv](https://docs.astral.sh/uv/). To try it without sending any mail:

```sh
git clone https://github.com/lucahls/jsg-adventskalender.git && cd jsg-adventskalender
uv sync --no-dev
cp config.example.toml config.toml && cp .env.example .env   # enter your tickets in config.toml
uv run --env-file .env jsg-adventskalender check
```

`check` is a dry run: it prints the mails instead of sending them and saves nothing.
Add `--date YYYY-MM-DD` to pretend it's another day.

## Configuration

```toml
year = 2026                         # year the tickets belong to
admin_email = "admin@mail.example"  # gets reminders and problem reports

[[tickets]]
number = 2564
owner = "Max"                       # used in the greeting
notify = ["me@mail.example", "oma@mail.example"]
```

The SMTP account goes into `.env` (see [`.env.example`](.env.example)). All other settings, like the check
times, are optional and documented in [`config.example.toml`](config.example.toml). Any setting can also be set as
an environment variable, e.g. `JSG_STATE_DIR` or `JSG_SMTP__PASSWORD`.

## Running as a service

For an always-on Linux host with systemd. The service runs as its own unprivileged, sandboxed user; the SMTP
credentials are only readable by root and passed in by systemd. Run as root:

```sh
# 1. Service user, uv, and the code (owned by root, read-only for the service)
useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin jsg-adventskalender
curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh
git clone https://github.com/lucahls/jsg-adventskalender.git /opt/jsg-adventskalender
cd /opt/jsg-adventskalender
git checkout <tag>   # latest release: https://github.com/lucahls/jsg-adventskalender/releases
UV_PYTHON_INSTALL_DIR=/opt/jsg-adventskalender/.python uv sync --no-dev --frozen --no-editable
chown -R root:jsg-adventskalender /opt/jsg-adventskalender && chmod -R g-w,o-rwx /opt/jsg-adventskalender

# 2. Config (readable by the service) and SMTP credentials (root only), then edit both
install -d -m 750 -o root -g jsg-adventskalender /etc/jsg-adventskalender
install -m 640 -o root -g jsg-adventskalender config.example.toml /etc/jsg-adventskalender/config.toml
install -m 600 -o root -g root .env.example /etc/jsg-adventskalender/smtp.env

# 3. Dry run as the service user, then start the service
cp deploy/jsg-adventskalender.service /etc/systemd/system/ && systemctl daemon-reload
systemd-run --pty --wait --collect --property=User=jsg-adventskalender \
  --property=EnvironmentFile=/etc/jsg-adventskalender/smtp.env \
  --setenv=JSG_CONFIG=/etc/jsg-adventskalender/config.toml \
  --setenv=JSG_STATE_DIR=/var/lib/jsg-adventskalender \
  /opt/jsg-adventskalender/.venv/bin/jsg-adventskalender check
systemctl enable --now jsg-adventskalender
```

**Updating:** in `/opt/jsg-adventskalender`, run `git fetch --tags && git checkout <new-tag>`, then repeat the
`uv sync` and `chown`/`chmod` lines from step 1 and `systemctl restart jsg-adventskalender`.

## How it works

At startup and at every check time, the service downloads each published day page it hasn't seen yet, caches the
winner table in `<state_dir>/<year>.json`, and looks up all watched tickets in the cached tables. A published day
never changes, so it is never downloaded again (about 24 requests per season), and a ticket that won is never
checked again.

| Mail            | To                     | When                                                       |
| --------------- | ---------------------- | ---------------------------------------------------------- |
| Win             | the ticket's `notify`  | a watched number appears in a winner table                 |
| Recap           | every `notify` address | all 24 days are published                                  |
| Season start    | `admin_email`          | first check in December (or a reminder to update `year`)   |
| Problem         | `admin_email`          | fetch failed, page layout changed, invalid config, crash   |

Temporary network errors are retried, problems are mailed once instead of on every check, and mails never contain
config values. Requests go out one at a time, 2 s apart, with a User-Agent that links to this repo.
The mail texts are in [`templates/`](src/jsg_adventskalender/templates/).

## Development

```sh
uv sync && uv run prek install   # dev dependencies and pre-commit hooks (ty, ruff)
uv run pytest
```

The program never reads `.env` itself; `uv run --env-file .env` loads it, just like systemd's `EnvironmentFile=`.
Pushing a tag `vX.Y.Z` on `main` creates a GitHub release; the package version comes from the tag.

## License

[MIT](LICENSE)
