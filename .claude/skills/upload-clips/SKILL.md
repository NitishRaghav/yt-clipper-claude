---
name: upload-clips
description: Upload every clip the user approved on the YouTube Clipper dashboard to YouTube. Use when asked to upload or publish approved clips.
---

# Upload approved clips

Tools: `clipper` only.

1. `clipper.list_clips(status="approved")`.
2. For each clip, oldest first, call `clipper.youtube_upload(clip_id)`.
   - Title, description and privacy come from the dashboard. Do not try to change them.
   - If it reports the daily limit is reached or YouTube is not connected, stop: the remaining clips stay approved for next time.
   - If one clip fails for another reason, note it and continue with the next.
3. Finish with one line: how many uploaded, how many left, and any errors.
