import json
import os
import re
import socket
import sys
import time

verb, _config, path = sys.argv[1], sys.argv[2], sys.argv[3]
text = open(path, encoding="utf-8").read()
mode = os.environ.get("FAKE_CADDY", "")
with open(os.path.join(os.path.dirname(path), "env-" + verb + ".json"), "w") as seen:
    json.dump({name: os.environ.get(name) for name in ("XDG_DATA_HOME", "XDG_CONFIG_HOME")}, seen)

if verb == "validate":
    if mode == "refuse":
        print(json.dumps({"level": "error", "msg": "unknown directive 'bogus'"}), file=sys.stderr)
        sys.exit(1)
    sys.exit(0)

if mode == "crash":
    print(json.dumps({"level": "info", "msg": "starting"}))
    print(json.dumps({"level": "error", "msg": "listen tcp: bind: permission denied"}))
    sys.exit(1)
if mode == "late-crash":
    time.sleep(0.1)
    print(json.dumps({"level": "error", "msg": "listen tcp: bind: address already in use"}))
    sys.exit(1)
if mode == "silent":
    time.sleep(60)
port = int(re.search(r"https_port (\d+)", text).group(1))
with socket.create_server(("127.0.0.1", port)) as server:
    server.listen()
    while True:
        server.accept()[0].close()
