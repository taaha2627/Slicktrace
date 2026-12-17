
import asyncio
import json
import os
from pathlib import Path

import websockets
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

TOKEN = os.getenv("OPENWATERS_TOKEN")
USER_AGENT = os.getenv(
    "OPENWATERS_USER_AGENT",
    "Slicktrace/1.0 (research project)"
)

URL = "wss://ais.openwaters.io/v1/stream"

# Test one region at a time.
TEST_BBOX = [[58.5, 9.5, 60.5, 11.5]]

async def main():

    if not TOKEN:
        print("ERROR: OPENWATERS_TOKEN missing from .env")
        return

    headers = {
        "Authorization": f"Bearer {TOKEN}",
        "User-Agent": USER_AGENT
    }

    try:
        async with websockets.connect(
            URL,
            additional_headers=headers,
            open_timeout=20,
            ping_interval=20,
            ping_timeout=20
        ) as ws:

            welcome = json.loads(await ws.recv())
            print("WELCOME:", json.dumps(welcome, indent=2))

            await ws.send(json.dumps({
                "type": "subscribe",
                "bbox": TEST_BBOX,
                "snapshot": True
            }))

            print("\nSubscription sent:", TEST_BBOX)
            print("Listening for 60 seconds...\n")

            received = 0

            try:
                async with asyncio.timeout(60):
                    while True:
                        raw = await ws.recv()
                        event = json.loads(raw)

                        print("MESSAGE:", json.dumps(event)[:1500])

                        if event.get("type") == "event":
                            received += 1

            except TimeoutError:
                print("\nTest duration completed.")

            print("\nTotal events received:", received)

    except Exception as exc:
        print("TEST ERROR:", repr(exc))


if __name__ == "__main__":
    asyncio.run(main())
