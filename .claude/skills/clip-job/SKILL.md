---
name: clip-job
description: Turn one queued dashboard job (a YouTube video or stream URL) into short clips with openshorts, trim and caption them, and register them on the dashboard for approval. Use when asked to process, clip or run a clipper job by id.
---

# Clip job

You are running one job from the YouTube Clipper dashboard. The argument is the job id.
Tools: `clipper` (our dashboard) and `openshorts` (the clipping engine). Use no other tools.

## Steps
1. `clipper.get_job(job_id)`. Read the URL, `max_clips`, `vertical`, `notes` (the user's wishes) and `rights_confirmed`.
   - If `rights_confirmed` is not 1: call `clipper.finish_job(job_id, "failed", "Rights not confirmed on the dashboard")` and stop.
     Never set openshorts' `confirm_rights` to true unless `rights_confirmed` is 1. That is the user's attestation, not yours.
2. `clipper.report_progress(job_id, "downloading", 0.05, "starting openshorts")`.
3. `openshorts.process_video` with `source_url` = the job URL, `confirm_rights: true`, `target_clips` = `max_clips`,
   `captions: true`, and `output_format` vertical when `vertical` is 1.
   If it answers `needs_confirmation` for low quality, fail the job with that message; do not force it.
4. Poll `openshorts.get_job_status` until `completed` or `failed`. Between polls, report progress
   (`transcribing`, `analyzing`, `cutting`) with the latest log line. If it fails, `finish_job(..., "failed", <reason>)` and stop.
5. `openshorts.list_clips(job_id)`. For each clip decide, using the user's `notes`:
   - Keep it only if it is self-contained and worth watching on its own. Drop weak ones.
   - If the start or end cuts a sentence, or the clip has dead air, fix it with `openshorts.recut_clip`
     (`snap_to_words: true`, `reapply_captions: true`). Report stage `editing`.
   - Write a title (<= 90 characters, no clickbait lies) and a 1-3 sentence description.
6. For each clip you keep, `clipper.register_clip` with the clip's .mp4 (localhost download URL or local path),
   title, description, tags, a one-line `reason`, and the source-video start/end seconds when known.
7. `clipper.finish_job(job_id, "done", "<n> clips registered")`.

## Rules
- Never upload in this job. Uploads happen only after the user approves, in the upload-clips skill.
- Keep at most `max_clips` clips.
- If a tool errors twice in a row on the same step, fail the job with the error text rather than looping.
