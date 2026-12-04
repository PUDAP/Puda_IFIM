# IFIM Webapp access and Hermes chat deployment

- Date: 2026-12-04 SGT
- Host: `ifim-linux` (`100.66.76.12`, `ifim-linux.taimen-truck.ts.net`)
- PUDA Dashboard source: `main` at `053c355`
- Hermes source: `main` at `d61d619b52`, with a local Agents sidebar change

## Tailscale proxy

The `hermes-tailnet.service` user unit runs Caddy with
`~/.config/hermes-tailnet/Caddyfile`. The routes bind to the host's Tailscale
IPv4 address and accept the short MagicDNS name, the fully qualified name,
and the IP address.

| Service | Tailscale URL | Loopback upstream |
| --- | --- | --- |
| PUDA Dashboard | `http://ifim-linux:4000/` | `127.0.0.1:8770` |
| Hermes Webapp with PUDA Dashboard | `http://ifim-linux:5000/#/puda-overview` | `127.0.0.1:9120` |
| Grafana IFIM dashboard | `http://ifim-linux:3000/d/ifim/ifim` | `127.0.0.1:3000` |

The Hermes PUDA plugin stores `http://100.66.76.12:4000` in
`~/.hermes/plugin-data/puda-dashboard/connection.json`. After the port
change, the old address on port 8770 caused a connection error in the frame.
Saving the new address through the plugin restored its health check.

## Hermes update and session display

The Hermes updater switched the installation to the `main` channel,
rebuilt the Webapp, and restarted `hermes-gateway.service`. Telegram
reconnected after the restart. The source-filtered session API returned
local and Telegram rows independently. The Agents sidebar still displayed
them in one list, so the deployed renderer now groups messaging rows by
platform under each agent, with local rows under **Local chats**. The
change affects the sidebar display and preserves existing session history.

The sidebar fix remains local to the Hermes checkout. Review and retain it
when updating Hermes again, then rebuild the Webapp and verify both headings.

## Verification

- Tested Hermes sign-in and PUDA passwordless guest sign-in through the
  Tailscale short name, fully qualified name, and IP address.
- Confirmed the Hermes PUDA plugin read back the updated address and returned
  a successful health result.
- Rebuilt the Hermes renderer and verified **Local chats** and **Telegram**
  headings in a signed-in browser against the live Webapp. The focused
  sidebar test file passed 22 tests. No Telegram test message was sent.
- Verified Grafana health and signed in over Tailscale after resetting the
  existing `IFIM` account with the Grafana CLI. The `.env` setting covers
  initial setup of a fresh data volume.
