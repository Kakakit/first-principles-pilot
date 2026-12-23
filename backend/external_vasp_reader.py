"""Read one VASP directory. Sent verbatim to the registered Python interpreter."""
import base64
import hashlib
import json
import os
import re
import stat
import sys

SMALL = ('INCAR', 'POSCAR', 'KPOINTS', 'CONTCAR')
NAMES = SMALL + ('OUTCAR', 'OSZICAR', 'POTCAR', 'CHGCAR', 'WAVECAR', 'DOSCAR',
                 'EIGENVAL', 'PROCAR', 'vasprun.xml', 'vasp.out', 'LOCPOT', 'IBZKPT')


def inventory():
    files = {}
    for name in NAMES:
        try:
            s = os.lstat(name)
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(s.st_mode):
            raise ValueError(name + ' 不是普通文件，请使用原始文件目录')
        files[name] = dict(size=s.st_size, mtime=s.st_mtime_ns, ctime=s.st_ctime_ns,
                           dev=s.st_dev, ino=s.st_ino)
    return files


def inspect(root):
    if os.path.realpath(root) != root or not os.path.isdir(root):
        raise ValueError('请填写存在且不经过符号链接的真实目录')
    os.chdir(root)
    files = inventory()
    for name in ('INCAR', 'POSCAR', 'OUTCAR'):
        if not files.get(name, {}).get('size'):
            raise ValueError('缺少或为空的 ' + name + '，请选择单个 VASP 计算目录')
    if sys.argv[2:] == ['metadata']:
        return dict(root=root, files=files)
    data, hashes, lines, output_tags = {}, {}, {}, {}
    timing = ionic = singleton = ion_step = 0
    numeric = None
    lattice, remaining, start = [], 0, 0
    for name in SMALL + ('POTCAR', 'OUTCAR', 'OSZICAR', 'vasp.out'):
        if not files.get(name, {}).get('size'):
            continue
        sha = hashlib.sha256()
        with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as f:
            if name in SMALL:
                raw = f.read(1024 * 1024 + 1)
                if len(raw) > 1024 * 1024:
                    raise ValueError(name + ' 超过 1 MiB，无法核验')
                data[name] = base64.b64encode(raw).decode()
                sha.update(raw)
            elif name == 'POTCAR':
                for block in iter(lambda: f.read(1048576), b''):
                    sha.update(block)
            else:
                for i, raw in enumerate(iter(lambda: f.readline(65536), b''), 1):
                    sha.update(raw)
                    line = raw[:2048].decode(errors='replace').strip()
                    if name == 'vasp.out':
                        singleton += int('PMI server not found' in line)
                    elif name == 'OSZICAR':
                        cols = line.split()
                        if len(cols) >= 5 and cols[0] in ('DAV:', 'RMM:'):
                            numeric = [cols[1], cols[3], cols[4]]
                        if re.match(r'^\d+\s+F=', line):
                            ion_step = int(cols[0])
                    else:
                        if '=' in line and re.match(r'^(?:NIONS|NSW|ICHARG|EDIFF|ISPIN|ENCUT)\s*=', line):
                            match = re.match(r'^(\w+)\s*=\s*([-+.0-9EeDd]+)', line)
                            if match:
                                output_tags[match[1]] = match[2]
                        if 'NIONS =' in line:
                            count = re.search(r'\bNIONS\s*=\s*(\d+)', line)
                            if count:
                                output_tags['NIONS'] = count[1]
                        timing += int('General timing and accounting informations' in line)
                        if re.search(r'Iteration\s+\d+\s*\(\s*\d+\s*\)', line):
                            ionic = 0
                        if 'reached required accuracy' in line:
                            ionic = 1
                        # A pressure run can print "enthalpy is TOTEN" after the free energy.
                        if 'TOTEN' in line and re.match(r'free\s+energy\s+TOTEN\s*=', line):
                            lines['energy'] = line
                        for label in ('number of electron', 'Elapsed time (sec)'):
                            if label in line:
                                lines[label] = line
                        if 'direct lattice vectors' in line.lower():
                            lattice, remaining, start = [], 3, i
                        elif remaining:
                            lattice.append(line)
                            remaining -= 1
        hashes[name] = sha.hexdigest()
    if files != inventory() or os.getcwd() != root:
        raise ValueError('核验期间目录发生变化，请在计算结束后重试')
    summary = list(lines.values())
    if ionic:
        summary.append('reached required accuracy')
    if start and not remaining:
        summary += ['FPILOT_LATTICE_LINE=' + str(start), 'FPILOT_LATTICE_BEGIN'] + lattice + ['FPILOT_LATTICE_END']
    return dict(root=root, files=files, data=data, hashes=hashes, output_tags=output_tags, summary='\n'.join(summary),
                timing=timing, ionic=ionic, singleton=singleton, ion_step=ion_step, numeric=numeric)


if __name__ == '__main__':
    try:
        print(json.dumps(inspect(sys.argv[1]), ensure_ascii=True))
    except (OSError, ValueError) as exc:
        print(json.dumps({'error': str(exc)[:300]}))
