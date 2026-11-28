# Risks and limits

This project automates actions on YouTube. These are the things that can go wrong. None are cost risks; they are availability and account risks.

## 1. Copyright and strikes (highest impact)
Clipping and re-uploading other creators' videos can lead to Content ID claims, copyright strikes, demonetization or termination
of the channel you upload to. A source credit in the description does not grant permission, and "fair use" is decided case by case.
Mitigations built in: private uploads by default, human approval before upload, optional source credit.
Recommended: use a **separate test channel** first, prefer content you own or have permission to use, and keep approval on.

## 2. Downloading can break or be blocked
YouTube changes frequently and yt-dlp must be updated to keep up (a 403 appeared during development with an old version).
Heavy downloading from a home IP can trigger rate limits (429) or bot checks. Downloading may also conflict with YouTube's Terms of Service.
Mitigations: keep yt-dlp updated, process few videos, retry later.

## 3. YouTube API restrictions
- Default quota allows about 6 uploads/day.
- Unaudited projects upload as private only; public publishing needs Google's compliance audit.
- Consent screen in "Testing" expires refresh tokens after 7 days (publish the app to avoid this).
- Google can change quotas and policies at any time. Automated bulk uploading of near-duplicate or low-effort content can be flagged as spam.

## 4. Claude usage
The worker runs `claude -p` on your subscription. Automated heavy use can exhaust plan limits and pause clip selection until the limit resets.
Check Anthropic's current usage policy for your plan if you plan to run this at high volume.

## 5. Quality limits
- Clip selection relies on captions; auto-captions can be wrong.
- 9:16 is a center crop and may cut off the subject.
- Livestreams are processed only after they end.

## 6. Security
- The dashboard has no login. Only expose it via Tailscale Serve (private).
- The OAuth token grants upload access to your channel; keep `data/` private and out of git.
