"""Ordinary local watcher: fixed attempt, 300s interval, no submit capability."""
import os
import sys
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.execution import refresh
from backend.task_activity import deliver

key=sys.argv[1]
while True:
    try:
        record=refresh(key)
        if record['state'] in ('COMPLETED','FAILED'):
            if os.environ.get('FPILOT_NOTIFICATIONS','1')!='0':deliver()
            break
    except Exception as exc:
        print(str(exc),flush=True)
    time.sleep(300)
