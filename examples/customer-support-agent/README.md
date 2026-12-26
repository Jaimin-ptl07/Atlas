# Customer support agent

An agent that refunds orders. Atlas decides whether it may, an operator approves larger
amounts, and no failure makes the customer receive the money twice.

A few rules stand in for the language model, and the payment provider is pretend. You need
Docker with Compose 2.17 or later.

## Try it

From this directory:

```bash
docker compose up --build --detach --wait server console lookups worker
docker compose exec server cat /setup/operator
```

Sign in at http://localhost:3000 with those details. (If the port is taken, set
`CONSOLE_PORT`.) Then make the provider pay the next refund without ever answering, and ask
for one:

```bash
docker compose run --rm agent fail-next commit-then-timeout
docker compose run --rm agent ask --case 1042 "Refund 35.00 for INV-104"
```

1. The policy needs a person for this amount, so the agent waits.
2. Approve it under **Approvals** in the console.
3. The agent calls the provider, which pays but does not answer. Nobody can tell what
   happened, so Atlas records exactly that and lets nothing repeat it.
4. A few seconds later a lookup finds the refund at the provider. The action has succeeded,
   and the agent tells the customer.
5. The action's page shows each step, who took it, and the evidence.

Run the `ask` command again: the refund already happened, so nothing is sent.

| Try | What happens |
|---|---|
| `"Refund 15.00 …"` | Allowed without approval |
| `"Refund 150.00 …"` | Denied by [the policy](../policies/refund.json) |
| `fail-next timeout` | Nothing was paid. Once a lookup proves that, the agent sends it again |
| `fail-next decline` | The provider refuses, which is final |
| Stop the agent with Ctrl+C while it waits, then ask again | It continues where it was |

Use a new `--case` for each: one case has at most one refund. To see what the provider
paid, run `docker compose logs provider`. To remove everything, run
`docker compose down --volumes`.

## Read the code

| File | What it shows |
|---|---|
| `support_agent/payments.py` | **Start here.** A tool protected by Atlas, and the provider lookup |
| `support_agent/agent.py` | What an agent does with each answer |
| `support_agent/provider.py` | The pretend provider and its failures |
| `tests/test_scenarios.py` | Every scenario, tested against a real server |

`scripts/with-atlas.sh scripts/example-test.sh` in the repository root runs the tests.
