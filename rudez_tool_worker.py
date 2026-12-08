"""Isolated tool execution allows cancellation without terminating the GUI."""
import json
import sys
from rudez_daily_tools import TOOLS

if __name__ == '__main__':
    request = json.load(sys.stdin)
    tool = next(t for t in TOOLS if t.key == request['tool'])
    print(tool.handler(request['text'], request['config'], request['changes']))
