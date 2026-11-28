# Setup guide

Target machine: the always-on Mac mini (Apple silicon, macOS). Everything below is free.

## 1. Prerequisites
```bash
brew install ffmpeg yt-dlp node
npm i -g @anthropic-ai/claude-code  # or any install method from the Claude Code docs
claude                              # log in once with your Claude subscription
python3 --version                   # 3.11+ required
```
Check headless mode works (this is exactly what the worker runs):
```bash
echo 'reply with the word ok' | claude -p
```

## 2. Install the app
```bash
git clone <your-repo-url> Youtube_clipper && cd Youtube_clipper
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
./run.sh
```
Open http://127.0.0.1:8787. Add a short video URL; it should reach **done** with a clip waiting for approval.

## 3. Connect YouTube (one time)
1. Go to https://console.cloud.google.com, create a project (free, no billing needed).
2. **APIs & Services -> Library**: enable **YouTube Data API v3**.
3. **OAuth consent screen**: user type **External**, fill the app name and your email, add the scope
   `.../auth/youtube.upload`, and add your Google account as a **Test user**.
4. **Credentials -> Create credentials -> OAuth client ID -> Desktop app**. Download the JSON and save it as
   `data/client_secret.json`.
5. Authorize (needs a browser on the same machine):
   ```bash
   .venv/bin/python -m app.youtube auth
   ```
   Google shows "unverified app"; choose Advanced -> continue. This writes `data/token.json`.
6. **Important - avoid weekly re-login:** while the consent screen is in **Testing**, Google expires the refresh
   token after 7 days. On the consent screen click **Publish app** (status "In production"). You do not need to
   submit for verification for personal use; you will just see the unverified-app warning once.
7. The dashboard header should now show **YouTube connected**.

Uploads from an unaudited API project are forced to **private**. See [RISKS.md](RISKS.md).

## 4. Keep it running (launchd)
Edit the paths in `com.clipper.dashboard.plist` if your user or folder differs, then:
```bash
cp com.clipper.dashboard.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.clipper.dashboard.plist
launchctl list | grep clipper        # should show a PID
tail -f data/server.log
```
Stop/restart:
```bash
launchctl unload ~/Library/LaunchAgents/com.clipper.dashboard.plist
launchctl load   ~/Library/LaunchAgents/com.clipper.dashboard.plist
```
Also in **System Settings -> Energy**: enable "Prevent automatic sleeping" / "Start up automatically after a power failure", and make sure
the user stays logged in (a LaunchAgent only runs while logged in).

## 5. Reach the dashboard from your phone/laptop (free)
Default and recommended: **Tailscale Serve** (private to your own devices, no domain, no open ports).
1. Install Tailscale on the mini and on your other devices, sign in with the same account (free personal plan).
2. On the mini:
   ```bash
   tailscale serve --bg 8787
   tailscale serve status             # shows https://<mini-name>.<tailnet>.ts.net
   ```
3. Open that URL from any of your Tailscale devices.

Keep `CLIPPER_HOST` at `127.0.0.1` (the default). Tailscale connects locally, so the app is never exposed directly.

### Optional alternatives
- **Tailscale Funnel** (public URL, free): `tailscale funnel --bg 8787`. The dashboard has **no login yet**, so do not use
  Funnel until a login is added.
- **Cloudflare named tunnel + Access** (public with login): needs a domain on Cloudflare (about $10/year). The tunnel and Access are free.
- **Cloudflare quick tunnel**: free, but the URL changes on every restart and there is no login. Not recommended.

## 6. First real run checklist
- [ ] Short test video reaches **done**; the preview plays.
- [ ] YouTube shows **connected**.
- [ ] Approve one clip: it uploads as **private** and the "Open on YouTube" link works.
- [ ] Reboot the mini; the dashboard comes back by itself.
