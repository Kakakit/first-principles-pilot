"""Portable v2 check/error helpers. Vendor this file verbatim in each package."""
import json
import stat
import sys
import traceback
from pathlib import Path


class InputNotApplicable(ValueError):
    """A recognized input incompatibility, rather than a runtime failure."""


def input_file(item):
    path = Path(item['path'])
    info = path.stat()  # An unavailable prepared file is a retryable I/O error.
    if path.is_symlink() or not stat.S_ISREG(info.st_mode) or not info.st_size:
        raise InputNotApplicable(f'输入须为非空普通文件：{path.name}')
    if item.get('size_bytes', info.st_size) != info.st_size:
        raise OSError(f'已准备的输入大小变化：{path.name}')
    return path


def check_result(reason, applicable=True):
    print(json.dumps({'schema':'fpilot.extension-check.v2',
                      'status':'APPLICABLE' if applicable else 'NOT_APPLICABLE',
                      'reason':reason},ensure_ascii=False))
    return 0


def failure(action, exc):
    category = ('input' if isinstance(exc, InputNotApplicable) else
                'environment' if isinstance(exc, ImportError) else
                'io' if isinstance(exc, OSError) else 'error')
    if category == 'error':traceback.print_exc()
    print(f'[{action}:{category}] {type(exc).__name__}: {exc}', file=sys.stderr)
    return 2
