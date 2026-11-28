"""Start the studio database + demo UI: python MySolution/serve.py (from assigns/09)."""

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main() -> None:
    from studio_db import Limits, create_app

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    app = create_app(limits=Limits())
    print(f"Studio database UI  http://{args.host}:{args.port}/")
    print(f"REST API base       http://{args.host}:{args.port}/api/v1")
    print("Data is in-memory and clears when this process stops.")
    print("For collection runs, also start Assign07 on :8000 (LAMBDA3 JSON-RPC).")
    app.run(host=args.host, port=args.port, threaded=True, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
