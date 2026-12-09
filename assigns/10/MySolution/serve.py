"""Start the authenticated studio: python MySolution/serve.py (from assigns/10)."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)


def main() -> None:
    from studio_db import AppConfig, create_app

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--data-dir", default=None, help="directory for SQLite DB and backups")
    args = parser.parse_args()

    if args.data_dir:
        os.environ["STUDIO_DATA_DIR"] = args.data_dir

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    config = AppConfig.from_environ()
    app = create_app(config)
    print(f"Studio UI            http://{args.host}:{args.port}/")
    print(f"Sign in              http://{args.host}:{args.port}/signin")
    print(f"Register             http://{args.host}:{args.port}/register")
    print(f"REST API             http://{args.host}:{args.port}/api/v1")
    print(f"SQLite database      {config.database_path.resolve()}")
    print("Library data is durable. Sessions survive restart until they expire.")
    print("For collection runs, also start Assign07 via serve_lambda.py on :8000.")
    app.run(host=args.host, port=args.port, threaded=True, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
