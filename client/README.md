# Atlas console

The web console for people who approve and investigate actions: overview, actions with
their history, approvals, and exceptions.

```bash
npm install
npm run dev      # http://localhost:3000, needs the API on http://localhost:8000
npm run lint
npm run build && npm start
```

Create the first person with the commands in [server/README.md](../server/README.md).

| Variable | Meaning |
|---|---|
| `ATLAS_API_URL` | Where this server reaches the API. Default `http://localhost:8000` |
| `ATLAS_INSECURE_COOKIES` | `true` allows sign-in over plain HTTP on a host other than localhost. For trials only |

## How it works

- The browser talks only to this server. It keeps the session token in an HTTP-only cookie
  and calls the API with it (`lib/api.ts`), so scripts in the page cannot read the token.
- Pages are server components that read the API on every request. Nothing is cached.
- Buttons are hidden from people whose role cannot use them, but only the API decides.
- `lib/states.ts` holds the wording and signal of each state. An unknown outcome is never
  shown as a failure, and never offers a retry.

## Browser tests

`e2e/` runs in Google Chrome against a real server and worker, after `npm run build`:

```bash
scripts/with-atlas.sh scripts/console-test.sh   # from the repository root
```

`e2e-example/` tests the reference application in Docker Compose. Start it as
[its README](../examples/customer-support-agent/README.md) says, then run
`npx playwright test --config playwright.example.config.ts`.
