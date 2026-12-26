"""A support agent. A few rules stand in for the language model.

What matters here is what a model must not be trusted with: deciding whether a refund
is allowed, and whether it already happened.
"""

import asyncio
import re
from collections.abc import Callable

import httpx

import atlas as sdk
from support_agent.payments import Payments, refund_tool


def understand(message: str) -> tuple[str, int]:
    """Return the order and the amount in cents."""
    order = re.search(r"\bINV-\d+\b", message)
    amount = re.search(r"\b(\d+)\.(\d\d)\b", message)
    if not order or not amount:
        raise ValueError("Say which order and how much, such as: Refund 35.00 for INV-104")
    return order[0], int(amount[1]) * 100 + int(amount[2])


async def handle(
    atlas: sdk.Atlas,
    payments: Payments,
    *,
    case: str,
    message: str,
    patience: float = 600,
    poll_seconds: float = 1,
    say: Callable[[str], None] = print,
) -> str:
    """Work on the request until it has an answer, and return what to tell the customer."""
    order, amount = understand(message)
    say(f"Agent: wants to refund {amount / 100:.2f} for {order}")
    last = ""
    try:
        async with asyncio.timeout(patience):
            while True:
                try:
                    refund = await refund_tool(
                        atlas, payments, case=case, order=order, amount=amount
                    )
                    return f"Your refund is on its way ({refund})."
                except sdk.ActionAlreadySucceededError:
                    return "Your refund is on its way."
                except (sdk.ActionDeniedError, sdk.ActionRejectedError) as refused:
                    return f"We cannot refund this. {refused.action.state_reason}"
                except sdk.ActionFailedError:
                    return "The refund did not go through. Please contact your bank."
                except sdk.ApprovalPendingError:
                    status = "Waiting for an operator to decide"
                except sdk.OutcomeUnresolvedError:
                    status = "It may have been paid. Waiting until Atlas knows"
                except (sdk.ActionNotRunnableError, sdk.OutcomeNotRecordedError) as stopped:
                    status = str(stopped)
                except (httpx.HTTPError, sdk.AtlasUnavailableError) as failure:
                    status = f"No luck: {type(failure).__name__}"
                # Calling the tool again is always safe: Atlas decides whether it may run.
                if status != last:
                    say(f"Agent: {status}")
                    last = status
                await asyncio.sleep(poll_seconds)
    except TimeoutError:
        return "We are still working on your refund. We will let you know."
