"""Read a permitted packet and produce a read-only table."""
import json
import sys

packet = json.load(sys.stdin)
rows = [
    {"name": record.get("title", ""), "description": record.get("text", "")}
    for record in packet["records"]
]
json.dump({"rows": rows}, sys.stdout)
