# Operations guide

## Daily use
1. Open the dashboard, paste a YouTube video/livestream URL, choose 9:16 and max clips, click **Add**.
2. Watch the stage and progress bar. A short video takes about a minute; long ones take longer (download dominates).
3. Review each clip: play it, edit the title/description, then **Approve & upload** or **Reject**.
4. Published clips show an **Open on YouTube** link.

Settings (bottom of the page): auto-upload, privacy (`private`/`unlisted`/`public`), daily upload limit, credit source URL in the description, Claude model.
Turn auto-upload on only after you trust the clip quality.

## Quotas and limits
- YouTube Data API: default 10,000 units/day; an upload costs 1,600, so about **6 uploads/day**. The "Daily limit" setting stops the worker before that.
  Quota resets at midnight Pacific time. Request more in the Google Cloud console only if you really need it.
- Unaudited API projects upload as **private** regardless of the setting. Making them public needs Google's API compliance audit.
- Claude usage: each video sends its transcript to Claude, which counts against your subscription limits. To reduce it, lower **Max clips**, use a smaller model in settings, or skip very long videos.

## Updating
```bash
brew upgrade yt-dlp           # do this monthly, or immediately when downloads fail with 403/429
.venv/bin/pip install -U -r requirements.txt
launchctl unload ~/Library/LaunchAgents/com.clipper.dashboard.plist && launchctl load ~/Library/LaunchAgents/com.clipper.dashboard.plist
```

## Troubleshooting
| Symptom | Likely cause | Fix |
|---|---|---|
| Source fails with `HTTP Error 403` | yt-dlp too old or YouTube change | `brew upgrade yt-dlp`, then **Retry** |
| `HTTP Error 429` | too many requests from your IP | wait, lower volume; captions failures only log a warning |
| `No captions available` | video has no English captions | choose another video (Whisper fallback not built yet) |
| `Claude returned no JSON` | model replied with prose | **Retry**; check `claude -p` works in a terminal |
| `claude failed` | not logged in / limit reached | run `claude` interactively to log in; wait for limit reset |
| YouTube shows **not connected** | no `token.json` | follow SETUP step 3 |
| Upload fails with `invalid_grant` | refresh token expired (consent screen still in Testing) | publish the consent screen, delete `data/token.json`, re-run auth |
| Upload fails with `quotaExceeded` | daily quota used | wait until midnight Pacific; lower the daily limit |
| Clip stays `cutting` | ffmpeg error | check the clip's error text; ensure `ffmpeg` is installed |
| Dashboard unreachable remotely | Tailscale off or `serve` not set | `tailscale status`, `tailscale serve status` |
| Nothing happens after reboot | agent not loaded / not logged in | `launchctl list | grep clipper`; log in to the mini |

Logs: `data/server.log` (service output) and the **Activity log** on the dashboard.
Run in the foreground for debugging: `./run.sh`.

## Backups and cleanup
- Back up `data/clipper.db` (job history) and keep `data/client_secret.json` somewhere safe. `data/token.json` can be recreated by re-running auth.
- Disk grows with every source: `data/media/<id>/` holds the full download plus clips. Deleting a source in the dashboard removes its database rows
  but not its files, so periodically remove old folders: `rm -rf data/media/<id>` for finished sources.
- Never commit `data/` (it is git-ignored).

## Security checklist
- Keep `CLIPPER_HOST=127.0.0.1`; expose the dashboard only through Tailscale Serve.
- Do not use Funnel or a public tunnel until a login is added.
- Do not share `data/token.json`; it can upload to your channel.
