# Private pilot: account configuration

Compose optionally loads `.env.resend` from the project directory (Compose v2.24 or later). Keep the file out of Git and the image, and restrict access with `chmod 600 .env.resend`. Example (replace the administrator address for your installation):

```dotenv
VOICEPAD_ADMIN_EMAIL=owner@example.com
RESEND_API_KEY=
RESEND_FROM=
```

Set `RESEND_API_KEY` to a sending-only Resend key, preferably restricted to the verified sender domain. Set `RESEND_FROM` to a sender on that domain, for example `Voicepad <login@notifications.example.com>`. Leave both Resend values blank until you have both; partial configuration is rejected at startup. Do not share resolved Compose output or paste the key into chat. Docker administrators can inspect container environment variables.

Enable accounts with `VOICEPAD_ACCOUNTS=1` in the Compose `.env`, and set `VOICEPAD_PUBLIC_ORIGIN` to the exact HTTPS origin (including the port, if nonstandard, without a path). If a trusted ingress strips a public prefix such as `/voicepad`, set `VOICEPAD_BASE_PATH=/voicepad` as well. Put the account UI on an origin not shared with unrelated web apps. With a separate same-host HTTPS port, loopback-only backend, and a shared legacy URL, optional `VOICEPAD_LEGACY_REDIRECT_HOST` can redirect default-port browser pages and block API access on the old URL. Mac clients must use the new URL explicitly.

Use one server instance and persist `/data`. The account database (`accounts.sqlite3`) stores hashed credentials and verified email addresses. Back up the state directory privately. The administrator still verifies their email; existing profiles and historical usage are administrator-only. New verified accounts are pending until approved. Per-user profiles and usage are stored under `/data/users`. The existing server-side Codex connection remains the provider; users do not connect their own accounts. All accepted dictation requests still share the server's concurrency and provider limits.

API keys are visible only upon creation, expire after 90 days, and can call status, profile listing, and transcription. They cannot manage accounts or access the admin panel. Suspending an approved user invalidates their API keys and Mac connections.
