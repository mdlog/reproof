# Landing page

https://reproof.mdloglabs.org. One static page (`site/`) that explains the subnet and reads its live
numbers from the status snapshot, https://mdlog.github.io/reproof/status.json, in the browser. It
has no build step and no server code.

## How it is served

- **Railway.** Project `reproof-landing`, service `reproof-landing`, built from this directory's
  `Dockerfile`: Caddy serves `site/` on `:8080`. The service has no Railway domain.
- **Cloudflare.** `start.sh` also runs `cloudflared` when the service variable `TUNNEL_TOKEN` is set.
  The tunnel `reproof` lives in the Cloudflare account that holds `mdloglabs.org` (Networking →
  Tunnels), with one published route: `reproof.mdloglabs.org` → `http://localhost:8080`. The token
  is copied from that tunnel's page into the Railway variable by hand; it is never committed.
- If either Caddy or the tunnel stops, the container exits and Railway restarts it.

## Change it

```sh
cd landing
docker build -t reproof-landing . && docker run --rm -p 8080:8080 reproof-landing   # http://localhost:8080
railway up --service reproof-landing --ci                                           # deploy
```

The terminal in the hero replays the pilot of 14 December 2026. Its ids, times, blocks and answer
counts come from `docs/runs/check-pilot-20261214.json`; keep them in step if that run is redone.
`site/og.png` is the share image, a 1200×630 capture of the hero.
