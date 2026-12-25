"""Compatibility endpoints for the legacy template catalog. Installations ship empty."""
import hashlib
from pathlib import Path
from . import servers

SOURCE_ROOT = servers.RESOURCES / 'templates'
SOURCES = ()


def catalog():
    result = []
    registered = servers.load_registry()['hosts']
    for alias, filename, sha, program, evidence, supported, reason in SOURCES:
        if alias not in registered:
            continue
        path = SOURCE_ROOT / alias / filename
        try:
            intact = hashlib.sha256(path.read_bytes()).hexdigest() == sha
        except OSError:
            intact = False
        eligible = intact
        result.append(dict(key=alias, alias=alias, name=filename, scheduler='slurm' if filename.endswith('.slurm') else 'pbs',
                           program=program, source=str(path), source_hash=sha, evidence=evidence,
                           executable=eligible, reason='可按用户选择导入；提交前仍需资源和输入检查' if intact else '原稿缺失或 hash 已改变，可手动重新导入', source_intact=intact))
    return result


def source(key):
    entry = next((item for item in catalog() if item['key'] == key), None)
    if not entry or not entry['source_intact']:
        raise ValueError('已核对模板不存在或原稿发生变化；未导入')
    raw = Path(entry['source']).read_bytes()
    if hashlib.sha256(raw).hexdigest() != entry['source_hash']:
        raise ValueError('原稿 hash 已改变；未导入')
    return entry, raw.decode('utf-8')


def import_verified(key):
    from . import job_templates
    entry, text = source(key)
    original = job_templates.import_template(text, entry['alias'], entry['program'], entry['source'], entry['name'])
    return dict(original=original, template=original, adaptation_diff='')


def matches(text, alias):
    """Permit only the reviewed CPU body; resource headers remain separately validated."""
    from .job_templates import code_lines
    try:
        entry, expected = source(alias)
        config = servers.select_profile(alias)
        bound_paths = [
            'source ' + config['environment_script'],
            'MPI_RUN=' + config['mpi_executable'],
            'VASP_STD=' + config['vasp_executable'],
        ]
        return (entry['executable'] and text.splitlines()[0] == expected.splitlines()[0]
                and all(line in code_lines(expected) for line in bound_paths)
                and code_lines(text) == code_lines(expected))
    except (ValueError, OSError, IndexError):
        return False
