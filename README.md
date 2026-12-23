# AITA relationship reels, 3 a day

**Schedule (India time, IST):** 1:18 PM a standalone story; 7:18 PM Part 1 of a two-part
story; 10:18 PM Part 2; a 4:18 PM run only catches up a skipped reel. The workflow makes
each IST day's reels the day before (8:47 AM IST, backup 1:47 PM; same-day backups 12:47 AM
and 6:47 AM IST), since GitHub can start scheduled jobs 8 hours late. Releases are tagged
`reel-YYYY-MM-DD-s1|s2|s3` (IST date); a Claude scheduled task posts each to Instagram and
adds the first comment. YouTube uploads go up private right away. A daily review (9:07 AM
IST) reads the Instagram numbers and updates `state/learnings.md`, which the script writer
follows.

Every day this repo, on GitHub Actions (free):

1. Pulls the top r/AmItheAsshole posts of the week and keeps the relationship ones
   (partners, exes, weddings, in-laws) it hasn't used before.
2. Has an AI model pick the most argue-able one and rewrite it as a 130-165 word, first-person
   script (names changed, no copied sentences), with scene directions.
3. Voices it with Kokoro, an open-weights TTS that runs on the runner (no API cost).
4. Draws a flat illustrated reel: two characters whose faces and poses change each beat,
   speech bubbles, a prop, big punch-in captions, word-by-word subtitles, a progress bar
   and a "NTA or YTA?" end card. 1080x1920, 30 fps, 30 to 60 s (about 40 s).
5. Attaches the video and post text to a public GitHub release (`reel-YYYY-MM-DD`).
   A Claude scheduled task posts it to Instagram @wasitme.stories through the Windsor.ai
   connector at 5:48 PM New York. If `IG_ACCESS_TOKEN` is set, the job posts to Instagram
   directly instead.
6. Waits until the post time and uploads to YouTube Shorts (if the YouTube secrets are set).
7. Logs what it posted in `state/posted.json` so no story repeats.

## Post time

Default: **6:00 PM America/New_York, every day**. Evenings (about 6-9 PM local) are the
strongest window both platforms share in Buffer's 2026 data, and most AITA viewers are
in the US. To change it, set repository variables `POST_TIMEZONE` (e.g. `Asia/Kolkata`) and
`POST_HOUR` (24h), and move the cron in `.github/workflows/daily-reel.yml` to about
1.5 hours before that time, in UTC. After a few weeks, check Instagram Insights >
"Most active times" for your own followers and set it to their peak.

## One-time setup

Add these in **Settings > Secrets and variables > Actions > Secrets**:

| Secret | Where it comes from |
|---|---|
| `GEMINI_API_KEY` | Free. aistudio.google.com > Get API key (no card). Gemini's free tier writes the script. |
| `ANTHROPIC_API_KEY` | Optional, paid (a few cents a day). If set, Claude writes the script instead of Gemini. |
| `IG_USER_ID`, `IG_ACCESS_TOKEN` | See Instagram below |
| `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN` | See YouTube below |
| `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET` | Optional. Reddit now approves API apps one by one; without them the job uses Reddit's public listing, then the Arctic Shift archive. |

### Instagram
1. Make the Instagram account a **Professional** (Creator or Business) account and link it
   to a Facebook Page.
2. At developers.facebook.com create an app (type *Business*), add the **Instagram** product
   with **Facebook Login for Business**.
3. In Meta Business Settings > Users > **System users**, add a system user, give it the
   Page and the Instagram account, and generate a token for your app with
   `instagram_basic`, `instagram_content_publish`, `pages_show_list`,
   `pages_read_engagement`, `business_management`. System-user tokens don't expire.
4. `IG_USER_ID`: in the Graph API Explorer run `me/accounts?fields=instagram_business_account`
   and copy the `instagram_business_account.id`.

### YouTube
1. In Google Cloud Console create a project, enable **YouTube Data API v3**, set the OAuth
   consent screen to *External* and **publish it to Production** (in Testing mode the
   refresh token dies after 7 days), then create an OAuth client of type *Desktop app* and
   download its JSON.
2. On your computer: `pip install google-auth-oauthlib && python get_youtube_token.py client_secret.json`,
   sign in with the channel's Google account, and copy the three printed values into secrets.
3. Important: uploads from a new, unaudited API project are locked to **private**. Fill in
   Google's "YouTube API Services - Audit and Quota Extension" form for the project (free,
   usually takes a few days to weeks). Until it's approved, either publish the uploads by
   hand in YouTube Studio or set the repo variable `YT_PRIVACY=private`.

## Try it

- Actions > *Daily AITA reel* > **Run workflow** with `render` makes a video without
  posting; download it from the run's artifacts.
- `full` posts right away.
- Locally: `pip install -r requirements.txt`, download the two Kokoro files into `models/`
  (URLs in the workflow), then `python run.py --script samples/demo_reel.json --no-post`.

## Tweaks
- Voice: `VOICE_FEMALE` / `VOICE_MALE` (Kokoro voices like `af_bella`, `am_adam`),
  `VOICE_SPEED` (default 1.18).
- Background music: drop royalty-free `.mp3` files into `assets/music/`; one is picked at
  random and mixed in quietly. None is bundled.
- Look: colors, characters and props are in `reels/art.py`; layout and animation in
  `reels/render.py`.

## Things to know
- Stories belong to their Reddit authors. The script is rewritten, names are changed, and
  the caption credits r/AmItheAsshole, like the reference account does. YouTube may still
  limit monetization of "reused content" channels.
- The YouTube upload is marked as containing synthetic media (AI voice), and the video
  itself says "AI voice".
- Instagram allows 50 API posts a day and YouTube's default quota allows about 6 uploads a
  day, so one a day is well inside both.
