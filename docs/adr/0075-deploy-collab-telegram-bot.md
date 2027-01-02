# ADR-0075: Deploy Collab Telegram Bot for Book Submissions

* **Status**: 🟢 Accepted
* **Date**: 2027-01-02

## Context
[`vinhthang/dich_sach_bot`](https://github.com/vinhthang/dich_sach_bot) is the Telegram bot [@dich_sach_bot](https://t.me/dich_sach_bot). People send it a book file, and it submits the book to `collab-mcp`, reports progress, and sends back the Vietnamese translation. It also lists the published books. It is a Python service with an `arm64`-only image, `ghcr.io/vinhthang/collab-telegram-bot`. Its only state is one PostgreSQL table.

## Decision
1. **Package it in the umbrella chart** as `charts/vinhthang-fleet/templates/apps/collab-telegram-bot.yaml` (`collabTelegramBot` in `values.yaml`): one replica with the `Recreate` strategy on `arm10`, UID `10001`, a read-only root filesystem with a `512Mi` `/tmp`, no capabilities, and no service account token. The image is pinned by digest.
2. **Use long polling instead of a webhook.** The bot needs no Service, NodePort, or Caddy route. Port `8091` serves only `/healthz` for the liveness probe, which fails when the bot stops reading updates.
3. **Keep every credential in one retained Secret**, `apps/collab-telegram-bot-secrets`, created by hand per [ADR-0052](0052-ai-review-server-github-gitlab-pr-integration.md). The chart never renders it.

   | Key | Required | Value |
   | :--- | :--- | :--- |
   | `TELEGRAM_BOT_TOKEN` | Yes | From @BotFather |
   | `COLLAB_AGENT_KEY` | Yes | Contributor key from the `collab-mcp` `/admin` console. Its handle goes in `collabTelegramBot.agentHandle` |
   | `DATABASE_URL` | Yes | `postgresql://collab_telegram_bot:<password>@postgres.data.svc.cluster.local:5432/collab_telegram_bot` |
   | `BLOCKED_TG_USER_IDS` | No | Comma-separated Telegram user IDs. Kept here because this repository is public |

4. **Ship it disabled** (`collabTelegramBot.enabled: false`), because a push to `main` deploys the fleet at once, and a pod without its Secret would stay in `CreateContainerConfigError`.

## Enabling it
1. In the `collab-mcp` `/admin` console, create a contributor key with the handle `telegram-bot`.
2. Create the role and database `collab_telegram_bot` on `postgres-primary`, then the Secret above. The bot creates its own schema and table.
3. Set `collabTelegramBot.enabled: true` and push to `main`.

To stop new submissions without stopping the bot, set `collabTelegramBot.submissionsEnabled: false`.

## Consequences
* **Positive**: The bot needs no volume or public endpoint, and the nightly `pg_dumpall` backup already covers its database.
* **Negative / Trade-offs**: Anyone on Telegram can submit up to 3 books a day, and `collab-mcp` translates and publishes them without an approval step. A new image needs a digest change in `values.yaml`; the bot is not in the webhook receiver's automatic rollout list.
