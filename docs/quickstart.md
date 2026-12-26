# Quickstart

Protect one action of your own agent. To only watch Atlas work, try the
[customer support agent](../examples/customer-support-agent/README.md) instead.

You need Docker with Compose 2.20 or later, and [uv](https://docs.astral.sh/uv/).

## 1. Start Atlas

```bash
git clone https://github.com/Jaimin-ptl07/Atlas.git && cd Atlas
cp server/.env.example server/.env
export COMPOSE_FILE=compose.yaml:compose.dev.yaml COMPOSE_PATH_SEPARATOR=:
docker compose up --build --detach --wait postgres server control-worker console
docker compose exec server alembic upgrade head
```

This is for trying it on your own computer. For anything else, see
[running Atlas in production](operations/deployment.md).

## 2. Create a project

Each command prints the ID that the next one needs:

```bash
atlas() { docker compose exec server python -m app.admin "$@"; }
atlas create-tenant acme
atlas create-project <tenant id> support
atlas create-agent <project id> refund-bot
atlas create-key <project id> local
```

Keep the key; it is shown once. Create yourself as an operator, and note the password:

```bash
atlas create-user <tenant id> you@example.com
atlas set-role <project id> <user id> operator
```

## 3. Say what is allowed

Without a policy, Atlas denies everything. This one asks a person each time. Save it as
`policy.json` in `server/app`, which the development container can read:

```json
[
  {
    "decision": "require_approval",
    "reason": "A person checks every refund.",
    "approval_ttl_seconds": 3600
  }
]
```

```bash
atlas set-policy <project id> payments.refund app/policy.json
```

## 4. Protect the action

Save as `refund.py` in the repository root. Replace `call_provider` with your own tool:

```python
import asyncio
import os

from atlas import ActionNotRunnableError, Atlas, Resource


async def call_provider(amount: int, idempotency_key: str) -> str:
    print("Paying", amount)
    return "re_1"


async def main() -> None:
    async with Atlas("http://localhost:8000", api_key=os.environ["ATLAS_API_KEY"]) as atlas:
        try:
            async with atlas.action(
                name="payments.refund",
                operation_key="case:7:refund:1",
                agent="refund-bot",
                resource=Resource("invoice", "INV-7"),
                input={"amount": 3500, "currency": "EUR"},
            ) as attempt:
                reference = await call_provider(3500, attempt.idempotency_key)
                attempt.mark_applied(provider_reference=reference)
        except ActionNotRunnableError as stopped:
            print(stopped)


asyncio.run(main())
```

```bash
export ATLAS_API_KEY=<key>
uv run --with ./packages/python-sdk refund.py
```

It says `AWAITING_APPROVAL`, and nothing was paid. Sign in at http://localhost:3000, approve
the request, and run it again: now it pays. Run it a third time, and Atlas stops the duplicate.

## 5. Before you rely on it

- **Choose the operation key well.** It names the business operation, such as "first refund for
  case 7". A random key, or one with the current time in it, protects nothing.
- **Mark only what you know.** A timeout is `mark_unknown`, or simply let the exception through.
- **Add a lookup**, so that unknown outcomes settle themselves:
  [settling unknown outcomes](../packages/python-sdk/README.md#settling-unknown-outcomes).
- If the effect is in your own database, copy the
  [financial correction](../examples/financial-correction/README.md) instead.
- Read the [known limitations](../CHANGELOG.md#known-limitations).

To remove everything: `docker compose down --volumes`.
