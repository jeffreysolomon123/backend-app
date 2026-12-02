import os
import sys

import uvicorn


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    port = int(os.getenv("PORT", "8000"))
    print(f"Open http://localhost:{port}")
    uvicorn.run("app.server:app", host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
