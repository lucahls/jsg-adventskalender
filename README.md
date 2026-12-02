# jsg-adventskalender

A small service that watches the
[JSG-Förderverein Adventskalender](https://www.jsg-nv.de/foerderverein/adventskalender/)
and sends an email as soon as one of your ticket numbers wins, so you don't have to check the
daily winner tables by hand.

> [!IMPORTANT]
> This is an unofficial hobby project and is not affiliated with the JSG-Förderverein or the
> Julius-Stursberg-Gymnasium.

## Features

- **Watch many numbers.** Each ticket has its own owner and list of people to notify.
- **Win notifications.** The mail tells you what you won, who sponsored it, and lists every prize of that day.
- **Late additions are covered.** Add a number mid-season and it is checked against all days already published.
- **Gentle on the website.** Every day is downloaded exactly once, about 24 requests per season.
- **Runs for years.** Every December 1st you get a reminder to enter the new year's numbers.
- **Tells you when something breaks.** Fetch failures, layout changes, missing days, and crashes are mailed
  to an admin address, once per problem.
- **Simple to run.** One systemd service, one TOML file, no database.

## Installation

The service is meant for a small, always-on Debian host. All commands below are run as root.

**1. Create the service user, install uv and the service**

The service runs as its own system user without a shell or home directory. The code is owned by root, so the
service cannot modify it.

```sh
useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin jsg-adventskalender

curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh

git clone https://github.com/lucahls/jsg-adventskalender.git /opt/jsg-adventskalender
cd /opt/jsg-adventskalender
git checkout v1.0.0   # pick the latest release tag
UV_PYTHON_INSTALL_DIR=/opt/jsg-adventskalender/.python uv sync --no-dev --frozen --no-editable
chown -R root:jsg-adventskalender /opt/jsg-adventskalender && chmod -R g-w,o-rwx /opt/jsg-adventskalender
```

**2. Configure it**

```sh
install -d -m 750 -o root -g jsg-adventskalender /etc/jsg-adventskalender
install -m 640 -o root -g jsg-adventskalender config.example.toml /etc/jsg-adventskalender/config.toml
install -m 600 -o root -g root .env.example /etc/jsg-adventskalender/smtp.env
```

Then edit both files:

- `config.toml` holds the year, your ticket numbers, the recipients, and the admin address.
  The service can read it, but not change it; other users can't read it at all.
- `smtp.env` holds the mail server credentials. Only root can read it; systemd passes it to the service.

```toml
year = 2026
admin_email = "admin@mail.example"
check_times = ["12:00", "20:00"]

[[tickets]]
number = 2564
owner = "Max"
notify = ["me@mail.example"]

[[tickets]]
number = 1610
owner = "Oma"
notify = ["oma@mail.example", "me@mail.example"]
```

| Path                                   | Owner                    | Mode  | Service access     |
| -------------------------------------- | ------------------------ | ----- | ------------------ |
| `/opt/jsg-adventskalender/`            | root:jsg-adventskalender | `750` | read               |
| `/etc/jsg-adventskalender/config.toml` | root:jsg-adventskalender | `640` | read               |
| `/etc/jsg-adventskalender/smtp.env`    | root:root                | `600` | none (via systemd) |
| `/var/lib/jsg-adventskalender/`        | jsg-adventskalender      | `700` | read/write (state) |

The state directory is created by systemd (`StateDirectory=`). The unit also sandboxes the process
(read-only file system, no capabilities, restricted system calls); see `systemd-analyze security jsg-adventskalender`.

**3. Try it, then start the service**

```sh
cp deploy/jsg-adventskalender.service /etc/systemd/system/
systemctl daemon-reload

# Single check as the service user, with the service's config, credentials and state.
# `check` is always a dry run: it prints mails instead of sending them and saves nothing.
systemd-run --pty --wait --collect --property=User=jsg-adventskalender \
  --property=EnvironmentFile=/etc/jsg-adventskalender/smtp.env \
  --setenv=JSG_CONFIG=/etc/jsg-adventskalender/config.toml \
  --setenv=JSG_STATE_DIR=/var/lib/jsg-adventskalender \
  /opt/jsg-adventskalender/.venv/bin/jsg-adventskalender check

systemctl enable --now jsg-adventskalender
journalctl -u jsg-adventskalender -f
```

Check times use the host's local time zone (`timedatectl set-timezone Europe/Berlin`).

**Updating:** `git fetch --tags && git checkout <new-tag> && uv sync --no-dev --frozen --no-editable`, repeat the
`chown`/`chmod` from step 1, then `systemctl restart jsg-adventskalender`. Config changes need no restart; they are
picked up on the next check.

## How it works

### One check run

The service checks once at startup and then at every time in `check_times`. Each run looks like this:

```mermaid
sequenceDiagram
    autonumber
    participant L as Service loop
    participant C as Checker
    participant S as State file
    participant W as jsg-nv.de
    participant M as Mail

    L->>C: run(today)
    C->>S: load state of the current year
    opt first run in December
        C->>M: season mail to admin (watched tickets, or reminder to update the config)
    end
    loop every day from 1 to min(today, 24) that is not cached
        C->>W: GET /{year}/{day}.html
        alt 200 OK
            W-->>C: day page
            C->>C: parse winner table
            C->>S: cache the day's prizes
        else 404 and the day is today
            W-->>C: not published yet, try again at the next check
        else 404 for a past day, request failed after retries, or unexpected table
            C->>M: problem report to admin (once per problem)
        end
    end
    C->>C: build index of all winning numbers
    loop every ticket that has not won yet
        opt ticket number is in the index
            C->>M: win mail to the ticket's recipients
            C->>S: mark ticket as notified
        end
    end
    opt all 24 days cached
        C->>M: recap mail to every recipient (their tickets, all prizes)
    end
    C-->>L: done, sleep until the next check time
```

### Details

- **Caching.** A published day never changes, so its parsed winner table is stored in
  `<state_dir>/<year>.json` and never downloaded again. Once today's page is cached, a run makes no requests.
- **Minimal rechecking.** All cached days are combined into one index of winning numbers, so checking a ticket is
  a single lookup. A number can only win once, so tickets that already won are never checked again.
- **Backfill for new tickets.** A ticket added mid-season is looked up in the same index on the next run, which
  covers every day published so far without any extra requests.
- **New year, new numbers.** URLs and state follow the current year automatically. `year` in the config marks which
  year the listed tickets belong to. If it does not match the current December, you get a reminder and nothing is
  checked, so last year's numbers never produce false wins.
- **Reliability.** Requests that fail with a temporary error (network problem, HTTP 429 or 5xx) are retried after
  10 s, 60 s, and 5 min; other errors are reported right away. A mail that cannot be sent is retried at the next
  check. The config is reloaded before every run; an invalid config is reported and the previous one stays in use.
- **Error mails.** Problems with a day (missing, unreachable, unexpected layout) are mailed once per day and year.
  Crashed runs and invalid configs are mailed when they first occur and then at most once every 24 h while they
  persist; once fixed, a recurrence is mailed right away. Mails never contain the config's values, so no secrets.
- **Politeness.** Requests are sent one at a time, 2 s apart, with a descriptive User-Agent. The site's
  "Gewinnabfrage" form endpoint is never used.

### Mails

| Mail              | Recipient              | When                                                                      |
| ----------------- | ---------------------- | ------------------------------------------------------------------------- |
| Win               | the ticket's `notify`  | a watched number appears in a winner table                                |
| Season started    | `admin_email`          | first run in December, config is for the current year                     |
| Update the config | `admin_email`          | first run in December, config is still for an earlier year                |
| Recap             | every `notify` address | once all 24 days are published: their tickets' results, all prizes by day |
| Problem           | `admin_email`          | fetch failed, unexpected page layout, day missing, invalid config, crash  |

The texts live in [`src/jsg_adventskalender/templates/`](src/jsg_adventskalender/templates/) and use
`$placeholder` syntax (Python's `string.Template`).

## Development

```sh
uv sync
uv run prek install                                                 # pre-commit hooks: ty, ruff check, ruff format
cp config.example.toml config.toml && cp .env.example .env          # then edit both
uv run --env-file .env jsg-adventskalender check                    # always a dry run: print mails, don't send or save state
uv run --env-file .env jsg-adventskalender check --date 2026-12-05  # pretend it's another day
uv run pytest
```

The program itself never reads `.env`: `uv run --env-file .env` loads it into the environment, just like
systemd's `EnvironmentFile=` does in production. Leave it out for `pytest`, so tests don't see your credentials.

| Module       | Purpose                                                    |
| ------------ | ---------------------------------------------------------- |
| `cli.py`     | `serve` (systemd) and `check` (single dry run) commands    |
| `service.py` | check run and service loop                                 |
| `scraper.py` | fetching and parsing the day pages                         |
| `mail.py`    | rendering templates and sending mail                       |
| `models.py`  | prizes and the per-year state file                         |
| `config.py`  | settings from TOML and environment variables               |

**Releases:** pushing a tag `vX.Y.Z` that points to a commit on `main` creates a GitHub release with notes
generated from the merged pull requests. The package version is taken from the tag.

## License

[MIT](LICENSE)
