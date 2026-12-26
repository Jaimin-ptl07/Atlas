import argparse
import asyncio
import os
from pathlib import Path

from atlas import Atlas
from support_agent.agent import handle
from support_agent.payments import Payments
from support_agent.provider import FAILURES, Provider


def connect() -> Atlas:
    key_file = os.environ.get("ATLAS_API_KEY_FILE")
    key = Path(key_file).read_text().strip() if key_file else os.environ["ATLAS_API_KEY"]
    return Atlas(os.environ.get("ATLAS_ENDPOINT", "http://localhost:8000"), api_key=key)


async def run(arguments: argparse.Namespace, payments: Payments) -> None:
    if arguments.command == "fail-next":
        await payments.fail_next(arguments.mode)
        print(f"For the next refund, the provider {FAILURES[arguments.mode]}.")
        return
    async with connect() as atlas:
        if arguments.command == "lookups":
            await atlas.run_lookups({"payments.refund": payments}, poll_seconds=1)
        reply = await handle(
            atlas,
            payments,
            case=arguments.case,
            message=arguments.message,
            patience=arguments.patience,
        )
        print(f"To the customer: {reply}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m support_agent")
    commands = parser.add_subparsers(dest="command", required=True)
    ask = commands.add_parser("ask", help="handle a customer's request")
    ask.add_argument("message", help='such as "Refund 35.00 for INV-104"')
    ask.add_argument("--case", required=True, help="the same number means the same refund")
    ask.add_argument("--patience", type=float, default=600, help="seconds to keep trying")
    commands.add_parser("lookups", help="settle refunds whose outcome is unknown")
    fail = commands.add_parser("fail-next", help="make the provider's next refund go wrong")
    fail.add_argument("mode", choices=FAILURES)
    provider = commands.add_parser("provider", help="run the pretend payment provider")
    provider.add_argument("--port", type=int, default=9000)

    arguments = parser.parse_args()
    if arguments.command == "provider":
        Provider(("", arguments.port)).serve_forever()
    url = os.environ.get("PROVIDER_URL", "http://localhost:9000")
    asyncio.run(run(arguments, Payments(url)))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
