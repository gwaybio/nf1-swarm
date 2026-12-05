# Discord Gateway Setup — nf1-swarm

## Working procedure (verified)

### 1. Create Discord Application
https://discord.com/developers/applications → New Application → note the **Application ID**.

### 2. Create the Bot
Left sidebar → **Bot**. Set avatar/name here.

### 3. Enable Privileged Gateway Intents
Bot page → scroll to **Privileged Gateway Intents** → enable:
- Server Members Intent
- Message Content Intent

Save Changes.

### 4. Get the Bot Token
Bot page → Token → **Reset Token** → copy immediately (shown once only).

### 5. Run Hermes gateway setup
```bash
hermes gateway setup
```
Select Discord, paste the bot token. The wizard asks for a **home channel ID** (not a server ID). To get it: in Discord, enable Developer Mode (User Settings → Advanced → Developer Mode), then right-click the target channel → Copy Channel ID. The wizard does **not** print an invite link despite what the docs say — generate the invite URL manually in the next step.

### 6. Generate the invite URL manually
Replace `YOUR_APP_ID` with the Application ID from Step 1:
```
https://discord.com/api/oauth2/authorize?client_id=YOUR_APP_ID&permissions=309237763136&scope=bot%20applications.commands
```
Open in browser → select server → Authorize. The bot will appear in the server member list under Apps/Bots.

**Note:** The OAuth2 → URL Generator tab in the portal does not show a permissions integer field directly. Skip it and use the URL above. The `%20` between `bot` and `applications.commands` is required — a plain space or missing `applications.commands` causes "invalid form body".

### 7. Talk to the bot
The bot appears in the server member list under Apps/Bots only **after the OAuth invite URL is opened and authorized** (Step 6). If the bot is not in the member list, the invite step was skipped — redo Step 6. Once present, mention the bot by name in a channel (e.g. `@Graude hello`) or DM it directly (find it in the member list under Apps, click Message). Apps cannot be @mentioned the same way as users in some Discord UI versions — if mention doesn't work, use DM.

## GitHub → Discord notifications

For targeted CI/PR event notifications (not the noisy everything-firehose):

1. In Discord: Edit Channel → Integrations → Webhooks → New Webhook → copy URL
2. In GitHub repo: Settings → Secrets → Actions → New secret: `DISCORD_WEBHOOK_URL`
3. Add `if: failure()` curl step to CI workflows — see `nightly-dream.yml` and `ci.yml` for the pattern already in the repo.

Events to notify: CI failure, nightly dream failure, PR opened.
Events to skip: every push, every issue comment (too noisy).

## Which profile runs the Discord gateway?
The `graude` profile. The gateway must be running: `hermes gateway status`.
To run as a persistent service: `hermes gateway install && hermes gateway start`.
