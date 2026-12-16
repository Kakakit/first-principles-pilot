"""Run backend unittest discovery (or named tests) in a disposable workspace."""
import os
from pathlib import Path
import sys
import tempfile
import unittest


def main():
    project = Path(__file__).resolve().parents[1]
    os.chdir(project)
    sys.path[:0] = [str(project), str(project / 'tests')]
    with tempfile.TemporaryDirectory(prefix='fpilot-tests-') as tmp:
        # Modules bind storage.ROOT during import. Configure before discovery and
        # propagate isolation to subprocesses (including worker restart tests).
        for key in list(os.environ):
            if key.startswith('FPILOT_'):
                del os.environ[key]
        os.environ.update(FPILOT_WORKSPACE=str(Path(tmp) / 'workspace'),
                          FPILOT_REMOTE_DISABLED='1', FPILOT_NOTIFICATIONS='0',
                          MPLCONFIGDIR=str(Path(tmp) / 'matplotlib'),
                          PYTHONDONTWRITEBYTECODE='1')
        sys.dont_write_bytecode = True
        args = sys.argv[1:] or ['discover', '-s', 'tests']
        unittest.main(module=None, argv=[sys.argv[0], *args])


if __name__ == '__main__':
    main()
