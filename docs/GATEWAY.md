# Hosting an intake

`reproof gateway` puts an HTTP API and a web form in front of a validator's intake directory, so a bug bounty program can send reports without an account on the validator's machine. The gateway writes reports into the intake and reads verdicts. It never runs submitted code and holds no wallet.

```
client --HTTPS--> TLS proxy --loopback--> reproof gateway --files--> validator
```

## Start it

Run it on the validator's machine, as the same user as the validator:

```bash
reproof gateway key add acme --data gateway-data --daily-limit 50     # prints the key once
reproof gateway serve --intake intake --state state --data gateway-data
```

`--intake` and `--state` are the validator's `--intake` and `--state-dir`. `gateway-data` holds the key hashes and the record of who sent what; keep both across restarts.

| Flag | Default | Meaning |
|---|---|---|
| `--host` | `127.0.0.1` | Address to listen on. The gateway speaks plain HTTP, so leave it on loopback |
| `--port` | `8090` | Port |
| `--domains` | `evm` | `evm`, `c` or both |
| `--max-queue` | `100` | Reports that may wait before new ones get a 503 |
| `--restricted` | off | Take restricted reports; see below |

C reports are off by default. The testnet miners cover only the C bug classes in the public corpus, so a refutation of other C code says little.

## TLS

Clients send an API key and unpublished code, so the gateway must sit behind HTTPS. With [Caddy](https://caddyserver.com/) and a domain that points at the machine, this is the whole configuration:

```
intake.example.org {
    reverse_proxy 127.0.0.1:8090
}
```

Open ports 80 and 443 for Caddy and leave 8090 closed.

## As a service

```ini
# /etc/systemd/system/reproof-gateway.service
[Unit]
Description=Reproof hosted intake
After=network-online.target

[Service]
WorkingDirectory=/path/to/reproof
ExecStart=/path/to/reproof/.venv/bin/reproof gateway serve --intake intake --state state --data gateway-data
Restart=always
RestartSec=5
UMask=0077

[Install]
WantedBy=multi-user.target
```

Without a `User=` line it runs as root. Set `User=` to the user the validator runs as: both write to the intake directory.

## Keys

```bash
reproof gateway key list --data gateway-data
reproof gateway key revoke <id> --data gateway-data
```

Only a SHA-256 of each key is stored. Adding or revoking a key takes effect on the next request, without a restart. A client sees only the reports its own key sent.

## The API

Every `/v1` call needs `Authorization: Bearer <key>`.

| Call | Answer |
|---|---|
| `POST /v1/reports` | `202 {"id", "status": "queued"}` |
| `GET /v1/reports` | This key's last 100 reports: id, time, status |
| `GET /v1/reports/ID` | The verdict. A confirmed one carries the PoC in `poc` |
| `GET /health` | `{"ok", "domains", "restricted"}`, no key needed |
| `GET /` | The web form |

The body of a `POST` is `{"name", "domain", "snapshot", "report_md", "spec", "restricted"}`. `snapshot` maps file paths to file contents; [CHECK.md](CHECK.md) describes it and the spec. `name`, `domain` and `restricted` are optional.

| Status | Why |
|---|---|
| 400 | The validator could not run this report; the message says what to change |
| 401 | No valid key |
| 404 | No such report, or another client's |
| 413 | The body is larger than a miner accepts |
| 429 | The key has used its reports for the last 24 hours |
| 503 | The queue is full, or too many requests at once |

## From a program's side

`reproof check` takes `--gateway URL` in place of the two directories, and reads the key from `REPROOF_API_KEY`:

```bash
export REPROOF_API_KEY=rpf_...
reproof check submit --gateway https://intake.example.org --snapshot ./my-target --report report.md --spec spec.json
reproof check wait <id> --gateway https://intake.example.org --out ./poc
reproof check replay <id> --gateway https://intake.example.org --snapshot ./my-target --spec spec.json
```

`replay` takes the PoC from the intake and runs it on your own files, in Docker on your own machine. It refuses a plain `http://` address other than loopback, and does not follow redirects, so the key goes only where you sent it.

## Restricted reports

A report marked `restricted` goes only to the miners the operator names:

```bash
reproof validator ... --trusted-miners <hotkey>,<hotkey>
reproof gateway serve ... --restricted
```

Both flags are needed. A validator without trusted miners fails such a report and sends it to nobody. If no trusted miner is online, the report waits.

Know what this does and does not protect:

- It limits who receives the code. It does not stop a trusted miner from keeping it.
- A miner that runs the `agent` policy sends the code to its model provider.
- The validator talks to miners over plain HTTP. Name only miners on the same machine or on a private network.
- Few miners see the report, so `undecided` is more likely.
