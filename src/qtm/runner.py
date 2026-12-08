"""Read the public stage registry used by the formal runner."""
import json

def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line]

