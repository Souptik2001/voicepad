# Email sign-in and account approvals

Use this with the [self-hosting guide](self-hosting.md#account-enabled-https). Account mode requires an HTTPS URL, a single Voicepad instance with persistent `/data`, and a Resend sending account. It is intended for small, approval-gated installations, not an internet-scale multi-tenant service.

## Configure email and the owner

1. [Verify a sending domain in Resend](https://resend.com/docs/dashboard/domains/introduction), then [create a sending-only key](https://resend.com/docs/dashboard/api-keys/introduction), restricted to that domain if possible.
2. From the repository root, create a private runtime file (skip the copy if it already exists):

   ```sh
   (umask 077; test -e .env.resend || cp .env.resend.example .env.resend)
   chmod 600 .env.resend
   ```

3. Edit `.env.resend` locally: set `VOICEPAD_ADMIN_EMAIL` to the exact email address you will sign in with, `RESEND_API_KEY` to your sending key, and `RESEND_FROM` to an address on the verified domain (for example `"Voicepad <login@notifications.example.com>"`). All three values are required when accounts are enabled. If you're staying in private mode, leave both mail fields blank or omit the file. The owner address is independent of the sending address.
4. Enable `VOICEPAD_ACCOUNTS=1` and set `VOICEPAD_PUBLIC_ORIGIN` in **`.env`**, not `.env.resend`. Use the exact HTTPS origin without a path or trailing slash. Follow the routing and startup steps in [self-hosting](self-hosting.md#account-enabled-https).

Compose injects `.env.resend` into the server at runtime; it is not part of the image. Keep it out of Git. Docker administrators can inspect container environment variables. Do not share resolved Compose output or credentials in a bug report. If you rotate the sending key, recreate the container and request a fresh code; outstanding codes will no longer verify.

## Sign in and approve users

- Open your HTTPS URL, request a code for the configured owner email, and enter the code from the email. The owner must verify their email too; the first visitor does not automatically become owner.
- Go to **Account** (`/account`) to manage access. A new user who verifies their email remains pending until you approve them. Approved users get their own profiles and usage; existing private-mode profiles and metrics are visible only to the configured owner in account mode.
- Open `/admin` as the owner to [connect Codex](self-hosting.md#connect-the-provider). This is a separate sign-in. Approved users share the server's provider connection and limits; they do not bring their own Codex account. Provider administration and user approval require the owner's browser session, not a Mac credential or API key.
- In the Mac app, open **VP → Setup…**, enter this HTTPS URL, click **Connect**, then **Sign In in Browser** if prompted. Finish in the browser and confirm the matching pairing code. The Mac stores its device credential in Keychain for that server URL. When switching URLs, sign in if the destination doesn't already have a valid saved credential. See the [Mac guide](../clients/macos/README.md).
- Optional API keys are shown once, expire after 90 days, and can call status, list profiles, and transcribe. They cannot administer the app. Users can revoke keys from **Account**; suspending a user invalidates their keys and Mac connections.

If mail does not arrive, check Spam and the Resend dashboard for delivery, suppression, or bounce status. A send accepted by Resend is not proof of inbox delivery. Never share a login code or key while troubleshooting.

`accounts.sqlite3` stores verified email addresses, approval state and credential digests; per-user files live under `/data/users`. Keep both in [private backups](self-hosting.md#persistent-data-and-backups). Avoid changing the owner email casually: the configured identity is granted the owner role and access to the original private-mode files.
