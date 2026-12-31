# ADR-0073: Deploy VietCalendar Bot, a Telegram MCP and REST Bridge

* **Status**: 🟢 Accepted
* **Date**: 2026-12-31

## Context
[`vinhthang/vietcalendar-bot`](https://github.com/vinhthang/vietcalendar-bot) lets agents send Telegram messages, read what people sent to the bot, and look up the lunar calendar, over MCP (`/mcp`) and REST (`/api/v1/*`). It is one Rust binary whose state is entirely in PostgreSQL. Its CI publishes an `arm64`-only image to `ghcr.io/vinhthang/vietcalendar-bot`.

Telegram's webhook calls and remote agents cannot complete a Google sign-in, so the `sso_auth` snippet would block both.

## Decision
1. **Package it in the umbrella chart** as `charts/vinhthang-fleet/templates/apps/vietcalendar-bot.yaml` (`vietcalendarBot` in `values.yaml`): one replica with the `Recreate` strategy on `arm10`, port `8089`, NodePort `30025`, UID `65532`, a read-only root filesystem, no capabilities, and no service account token. The image is pinned by digest.
2. **Keep every credential in one retained Secret**, `apps/vietcalendar-bot-secrets`, created by hand per [ADR-0052](0052-ai-review-server-github-gitlab-pr-integration.md). The chart never renders it.

   | Key | Required | Value |
   | :--- | :--- | :--- |
   | `DATABASE_URL` | Yes | `postgres://vietcalendar_bot:<password>@postgres.data.svc.cluster.local:5432/vietcalendar_bot` |
   | `MCP_AUTH_TOKEN` | Yes | Bearer token for agents |
   | `TELEGRAM_BOT_TOKEN` | No | From @BotFather. Without it the bot runs in `dry_run` mode |
   | `TELEGRAM_WEBHOOK_SECRET` | With the webhook | Checked on every Telegram update |
   | `TELEGRAM_ALLOWED_CHAT_IDS`, `TELEGRAM_CHAT_ID` | No | Allowed chats and the default chat. Kept here because this repository is public |

3. **Ship it disabled** (`vietcalendarBot.enabled: false`). A push to `main` deploys the fleet at once, and a pod without its Secret would stay in `CreateContainerConfigError`. The public health probe in `otel-collector` follows the same switch. It was enabled on 2026-12-31, after the Secret was created.
4. **Expose `bot.vinhthang.dev` without SSO** in `caddy/Caddyfile`. The service itself checks the Bearer token on `/mcp` and `/api/v1/*` and the webhook secret on `/telegram/webhook`, and rejects `/mcp` requests for hosts that are not in `PUBLIC_HOSTS`.

## Enabling it
1. Create the role and database on `postgres-primary`, then the Secret above. The service creates its own tables.
2. Run `scripts/gitops-sync.sh` to load the Caddyfile.
3. Set `vietcalendarBot.enabled: true` and push to `main`.
4. Register the webhook: `kubectl -n apps exec deploy/vietcalendar-bot -- /usr/local/bin/vietcalendar-bot webhook set https://bot.vinhthang.dev/telegram/webhook`.

## Consequences
* **Positive**: The bot needs no volume, and the nightly `pg_dumpall` backup already covers its database.
* **Negative / Trade-offs**: `/health`, `/swagger-ui/` and the OpenAPI document are public. A new image needs a digest change in `values.yaml`; the bot is not in the webhook receiver's automatic rollout list.
