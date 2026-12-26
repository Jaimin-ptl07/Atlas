# Threat model

What Atlas protects, against whom, and where it stops. Reviewed on 27 December 2026 by its
developers. No outside party has audited it.

## What matters

1. An action runs only if policy, and a person where required, allowed exactly that content.
2. An action whose outcome is unknown does not run again.
3. The history shows who asked, who decided, and what happened.
4. Tenants and projects do not see each other.

## The most important limit

**Atlas controls agents that ask it.** Code that holds the provider's credentials can call the
provider directly. Keep those credentials in the tool that uses the SDK, where the model and its
prompts cannot reach them, and never give them to the agent itself.

## Who might attack

| Attacker | What stops them | What remains |
|---|---|---|
| A misled or misbehaving agent | Policy at registration and again at the claim. No policy means no. Changed content for one operation key is refused | It can lie about its input, so the approver sees what it claims. It can also split a large action into small ones: policies see one action at a time |
| Someone with a stolen API key | One project only. A key cannot approve, settle outcomes, or change policies. `revoke-key` works at once | Until then they can register, claim, and report false outcomes. Restrict who can reach the API |
| Someone with an operator's session | 12 hours at most, ends on sign-out, password change, or `disable-user`. The token is in a cookie that scripts cannot read | They can approve. There is no second factor yet |
| Someone guessing passwords | 10 wrong ones for an email stop sign-in for 15 minutes. scrypt. Answers do not reveal who has an account | They can lock a person out for that time |
| Another tenant | Every query is scoped by the credential, and foreign keys include the tenant. Tests try every kind of access | One database for all. Use separate installations where that is not enough |
| A website that the operator visits | Same-site cookies, an origin check for every form, no framing, no cross-origin API access | |
| Someone who can read the database | API keys, sessions, and passwords are stored as hashes. Fields marked sensitive are never stored | Other input is readable, and so are webhook secrets, which signing needs |
| Someone who can write to the database | Nothing | They can change the history. It is append-only by design, not by proof |
| A webhook receiver, or someone posing as Atlas | Messages are signed with a time. Atlas does not follow redirects | Receivers have to check the signature |
| A flood of requests | Limits per credential, on size, and on simultaneous password checks | Floods without a credential need a limit in front of Atlas |

## Roles

| | API key | Developer | Operator | Administrator |
|---|---|---|---|---|
| Read the project | yes | yes | yes | yes |
| Register, claim, report, look up | yes | | | |
| Approve, reject, settle outcomes, repeat webhook messages | | | yes | yes |
| Publish policies | | | | yes |

Tenants, people, keys, and webhooks are managed with `python -m app.admin` by whoever can run
commands on the server. A webhook URL makes Atlas send requests from inside your network, which
is why no role can set one.

Applications decide `absence_proven_after`. A wrong value lets an action be repeated, and Atlas
cannot check it. See [reconciliation](../architecture/reconciliation.md).

## Personal data

- Atlas stores action input until you delete it. Mark sensitive fields, and send references
  instead of personal data where you can. There is no automatic deletion yet.
- Approvers see the input, except for sensitive fields, and are told that some are hidden.
- Backups contain everything that the database does.

## Known gaps

- No second factor and no single sign-on.
- No deletion after a retention time.
- The history is not protected against someone who controls the database.
- Nobody outside the project has reviewed it.
