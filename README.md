# Lang Distance in German (private AI version)

Every day at 07:00 a GitHub Action checks the Danish podcast *Lang Distance* for new episodes.
For each new one it:

1. transcribes the Danish audio with speaker labels (Gemini, free tier)
2. translates it fully into natural spoken German (Gemini), keeping every rider and team name unchanged
3. runs an automatic quality gate: a second AI pass scores every section for *natural German* and
   *clear context* (needs 8/10), and a code check makes sure every name from `glossary.txt` that appears
   in Danish also appears unchanged in German. Failing sections are rewritten up to 2 times
4. speaks it with free Microsoft neural German voices: Mads, Jakob and every guest get their own fixed voice
5. uploads the MP3 and a German transcript as a GitHub Release and adds it to `feed.xml`

On the first run it only does the latest episode. After that, each new episode as it comes out (max one per run).

Cost: €0 (GitHub Actions on a public repo, Gemini free tier, edge-tts).

## Setup (about 5 minutes)

1. **Gemini key:** go to https://aistudio.google.com/apikey, sign in with a Google account, click
   *Create API key*, copy it. No payment details needed.
2. **Save it in GitHub:** in this repo go to *Settings → Secrets and variables → Actions →
   New repository secret*. Name: `GEMINI_API_KEY`, value: the key.
3. **First run:** *Actions → German dub → Run workflow*. One hour of audio takes roughly 20–40 minutes.
4. **Apple Podcasts (iPhone):** *Library → ⋯ (top right) → Follow a Show by URL* and paste:
   `https://raw.githubusercontent.com/ItchyBoi/podcast-translate/main/feed.xml`

## Tuning

- `glossary.txt`: names that must never be translated. New names heard in episodes are added automatically.
- `pipeline/config.py`: voices, quality threshold (`MIN_SCORE`), rewrite count, Gemini models.
- Re-do one episode: *Run workflow* with its `guid` from `state.json`.

Private listening only. The feed is marked `itunes:block` so it never appears in podcast directories.
