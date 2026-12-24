# Changelog

## 3.1.1

Files
- A download resumed after the file changed on the server starts over. Before, it mixed both versions and was marked Done.
- A file that appears under the same name during a download is no longer replaced.
- Links that open a login or "expired" web page show an error instead of saving the page as the file.
- Removing a running download also deletes its partial files.

Video & audio
- MP3, M4A and original audio have their own "already downloaded" lists, so having the video doesn't block the MP3. The audio lists start empty.
- Downloads that were running when ZeroLink closed continue at the next start. Paused ones stay paused.
- Vertical videos show their real resolution (1080p, not 1920p) and the right size estimate.

Convert
- Fitting a size (Discord, WhatsApp, email...) works again with current ffmpeg builds. It failed on any clip with audio.
- Trimming to MKV, WebM, AVI or TS starts at the exact time. The video is re-encoded for that; "Keep original" still cuts on a keyframe.
- Resolution means the short side, so a vertical 1080x1920 clip stays 1080p.
- MKV to MKV keeps embedded fonts.
- HDR video converted to H.264, GIF or WebP gets normal SDR colours.

Setup
- yt-dlp, ffmpeg and deno are checked against their published SHA-256 before they are installed.
- Starting ZeroLink twice brings the open window forward.
