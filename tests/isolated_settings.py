"""Keep direct unittest invocations independent of saved machine defaults."""
from contextlib import ExitStack
from unittest.mock import patch

from backend import workbench_settings, job_templates, site_registration


def isolate_settings(case, root, *, server_files=False):
    stack = ExitStack()
    case.addCleanup(stack.close)
    # Some tests reuse a fixture by directly calling setUp/tearDown. The caller
    # must also close this stack in tearDown, since unittest won't run cleanups.
    stack.enter_context(patch.object(workbench_settings, 'ROOT', root))
    if server_files:
        stack.enter_context(patch.object(job_templates, 'ROOT', root))
        stack.enter_context(patch.object(site_registration, 'ROOT', root))
    return stack
