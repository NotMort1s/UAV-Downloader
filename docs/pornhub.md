# Pornhub

Latest fixes and local executable validation: [2026-11-13 dev report](pornhub-dev-validation-2026-11-13.md).

HLS source refresh and initialization byte ranges: [2026-11-14 follow-up](pornhub-hls-2026-11-14.md).

Refresh failure fallback and rotating initialization maps: [stability follow-up](pornhub-stability-2026-11-14.md).

Current-stage checkpoint: [2026-11-14 stage record](pornhub-stage-2026-11-14.md).
The [homepage and account-session proposal](pornhub-session-design-2026-11-14.md)
is saved for follow-up and has not been implemented.

Pornhub is available on the Browser site selector. The category selector combines
four standard feeds with the public category directory, refreshed every 30 minutes.
Search, categories and filters support pagination and batch selection. The filter
button offers sorting, time range, duration and HD; selected filters carry into
search and category changes. Reset clears the filter choices.

Ordinary public HTTPS video URLs and `/embed/<viewkey>` URLs are accepted. Supported
language hosts are canonicalized to `www.pornhub.com`; tracking query parameters do
not become part of the video identity. Premium, private videos and Shorties are
outside this adapter's supported input forms.

yt-dlp 2026.10.26 runs in an isolated process for metadata extraction. Cancellation
and the 75-second extraction deadline terminate and join that process. Proxy routing
follows the application's Direct/System/Manual preference. Signed media URLs and
request headers remain in memory. HLS and MP4 transfers use UAV's existing storage,
quality selection, speed limiting and stop controls. Media request headers are
preserved per job; they do not mutate the shared HTTP session. Resources without
strong validators require a full transfer rather than unsafe byte reuse.

Page, manifest and segment requests use a consistent browser identity to reduce
failures from UA-bound media signatures. Both MPEG-TS HLS and fragmented MP4 HLS
are supported, including rotating initialization maps with stable decoder
configuration and timestamp discontinuities. Complete ISO BMFF box boundaries
are checked before caching fMP4 fragments, and initialization bytes are hashed into
the media identity before verified fragments are concatenated and remuxed.
Multiple periods are remuxed individually and combined using FFmpeg's concat
demuxer. Codec/track/timescale changes are rejected rather than silently copied
into an incompatible MP4. A 410 triggers at most one metadata refresh; if refresh
fails, an existing same-quality MP4 candidate can still be tried. Without a
candidate, the task fails clearly and retains its proven resume blocks.

Watcher includes the newest feed and 96 category IDs captured on 2026-11-13. These
targets use newest-first ordering and confirm upload dates from each video's
VideoObject metadata. Missing dates are skipped instead of guessed from titles.
The browsing category directory continues to refresh live independently of this
stable Watcher snapshot.

Validation on 2026-11-13: three 1080p public samples completed through the prototype,
then the production adapter completed a fresh 98,873,155-byte 1080p MP4, with audio
and successful full FFmpeg decode. Live category/month/top-rated/HD/10–30 minute
results and search/newest/HD/under-10-minute results were checked. After fixing the
request identity and fMP4 handling, all three 1080p samples also passed complete
HLS downloads and strict full video/audio decoding with MP4 fallback disabled.
These checks establish the tested public-video workflows, not access from every
region or every possible format.

Offline tests cover URL boundaries, media request headers, quality fallback,
listing scope, composed filters, metadata-process cancellation and rendered Qt
filter/queue actions, a generated fMP4 HLS download and full decode, and the
comprehensive Qt smoke tool's manual-retry lifecycle. Run
`python -m pytest tests/test_pornhub.py -q` with a writable
pytest temporary directory; the live website is not required by these tests.
