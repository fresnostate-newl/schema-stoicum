# Schema Stoicum

*Descriptio Stoica: a Stoic schematic of one human life.*

A Memento Mori life calendar. Each life is a grid of 100–120 years; each year opens into
twelve months; each month into its days. Every day has a permanent ID
(`YYYY-MM-DD-` + 26 random digits) and a record organised around Stoic philosophy:

| Section | Stoic branch | What it holds |
|---|---|---|
| § I Physica | *Natura*, the order of nature | Flip-disc countdown, life statistics, the life grid, year view |
| § II Ethica | *Mores*, how to live | The four cardinal virtues, dichotomy of control, premeditatio malorum, amor fati |
| § III Logica | *Ratio*, clear thinking | Custom indices (Location, Home, …), search, the ledger, import/export |

## Run it (Podman)

```bash
git clone https://github.com/fresnostate-newl/schema-stoicum.git
cd schema-stoicum
podman compose up -d --build
```

Open **http://localhost:8080**. Your data lives in the `schema-stoicum-data` volume
(a single SQLite file) and survives restarts and upgrades.

Without compose:

```bash
podman build -t localhost/schema-stoicum .
podman run -d --name schema-stoicum -p 127.0.0.1:8080:8080 \
  -v schema-stoicum-data:/data localhost/schema-stoicum
```

### Start automatically (Quadlet / systemd)

```bash
mkdir -p ~/.config/containers/systemd
cp deploy/schema-stoicum.container ~/.config/containers/systemd/
systemctl --user daemon-reload
systemctl --user start schema-stoicum
loginctl enable-linger "$USER"     # optional: run even when logged out
```

### Password

By default the app is only reachable from this computer (`127.0.0.1`). To open it to your
network, change the port mapping to `8080:8080` **and** set a password:

```bash
SCHEMA_PASSWORD='something long' podman compose up -d
```

The browser then asks for a password (any username works). Use HTTPS through a reverse proxy
if it will cross an untrusted network; Basic auth alone sends the password unencrypted.

### Over Tailscale

To reach it from your other Tailscale devices without opening it to the LAN, publish the port
on this machine's Tailscale address as well. In `deploy/schema-stoicum.container`, uncomment
the second `PublishPort` line and put in the address from `tailscale ip -4`, then:

```bash
cp deploy/schema-stoicum.container ~/.config/containers/systemd/
systemctl --user daemon-reload && systemctl --user restart schema-stoicum
```

Open `http://<tailscale-ip>:8080` (or `http://<machine-name>:8080` with MagicDNS) from any
device on your tailnet. Tailscale encrypts the traffic, so a password is optional here; set one
if other people share your tailnet.

## No container? Open the file

`web/index.html` also works opened directly from disk. It then saves to the browser's
local storage instead of the server; the masthead shows **Browser only**. When you later
open the server edition in the same browser, it offers to copy those records to the server.

## Backups

- **In the app:** *Export JSON* (full backup, includes day IDs and the seed), *Export CSV*
  (spreadsheets), *Grid PNG*, *Print / PDF*.
- **The database:** `podman volume export schema-stoicum-data > schema-stoicum-backup.tar`

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `SCHEMA_PORT` | `8080` | Port inside the container |
| `SCHEMA_DATA` | `/data` | Where the SQLite database is stored |
| `SCHEMA_PASSWORD` | *(empty)* | If set, require HTTP Basic auth |

## API

All JSON. `GET /api/health` · `GET /api/state` · `PUT /api/state` (replace everything) ·
`PUT /api/settings` · `PUT /api/days/YYYY-MM-DD` · `DELETE /api/days/YYYY-MM-DD`

## Design

The server is ~250 lines of Python using only the standard library (`http.server`,
`sqlite3`), so the image has no third-party dependencies. The front end is a single HTML
file with no external requests: no CDNs, fonts or trackers.

## License

MIT. See [LICENSE](LICENSE).
