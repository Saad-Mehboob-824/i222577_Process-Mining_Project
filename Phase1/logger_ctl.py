"""Control the running logger:  python logger_ctl.py status|pause|resume|stop"""
import json
import sys
import urllib.request

from logger import config


def call(method, path):
    req = urllib.request.Request(f"http://127.0.0.1:{config.PORT}{path}", method=method, data=b"" if method == "POST" else None)
    with urllib.request.urlopen(req, timeout=3) as resp:
        return json.loads(resp.read())


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    try:
        if cmd == "status":
            result = call("GET", "/status")
        elif cmd in ("pause", "resume", "stop"):
            result = call("POST", f"/control/{cmd}")
        else:
            print(__doc__)
            sys.exit(2)
    except OSError:
        print("Logger is not running.")
        sys.exit(1)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
