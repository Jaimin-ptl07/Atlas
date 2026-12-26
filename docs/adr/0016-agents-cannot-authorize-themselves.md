# Agents cannot authorize themselves

API keys identify applications and can only register, read, and run actions. Deciding approvals and publishing policies needs a signed-in person with a role. We rejected giving API keys roles, which would be simpler for automation, because an agent that holds its own key could then approve its own refund or loosen the policy that stops it.

Sessions are opaque tokens stored as hashes in PostgreSQL, not signed tokens such as JWTs, so that disabling a person or signing out takes effect on the next request.

## Consequences

- Automating policy changes needs a person's session, or the `app.admin` command next to the database.
- Every request reads the session from the database.
- Single sign-on can replace the password step later without changing roles.
