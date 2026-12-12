"""Advisory comparison of the actual source and target VASP inputs."""
import math
import re

from . import incar_text


def text(value):
    return value.decode() if isinstance(value, bytes) else value


def sampling(files):
    """Compare mesh parameters, or the ordered point list. Never compare titles."""
    raw = text(files.get('KPOINTS'))
    try:
        if not raw:
            from pymatgen.io.vasp.inputs import Poscar
            tags = incar_text.parse(text(files['INCAR']))[0]
            spacing, gamma = incar_text.native_spacing(tags)
            if not files.get('POSCAR'):
                return None, f'KSPACING={spacing:g} · 待核对晶格'
            lattice = Poscar.from_str(text(files['POSCAR'])).structure.lattice
            grid = tuple(max(1, math.ceil(n / spacing)) for n in lattice.reciprocal_lattice.abc)
            center, shift = 'G' if gamma else 'M', (0., 0., 0.)
        else:
            lines = [re.split('[!#]', line)[0].split() for line in raw.splitlines()[1:]]
            lines = [line for line in lines if line]
            count = int(lines[0][0])
            center = lines[1][0][0].upper()
            if count > 0:
                path = center == 'L'
                mode = lines[2 if path else 1][0][0].upper()
                rows = lines[3 if path else 2:]
                width = 3 if path else 4
                points = tuple(tuple(float(x) for x in row[:width]) for row in rows)
                if mode not in 'RCK' or not points or any(len(p) != width for p in points):
                    raise ValueError()
                if (not path and len(points) != count) or (path and len(points) % 2):
                    raise ValueError()
                label = f'路径 · {len(points)//2} 段 × {count}' if path else f'显式点表 · {count} 点'
                return (path, count, mode, points), label
            if count != 0 or center not in ('G', 'M'):
                raise ValueError()
            grid = tuple(map(int, lines[2][:3]))
            shift = tuple(map(float, lines[3][:3])) if len(lines) > 3 else (0., 0., 0.)
            if len(grid) != 3 or min(grid) < 1 or len(shift) != 3:
                raise ValueError()
        label = ('Γ ' if center == 'G' else 'MP ') + '×'.join(map(str, grid))
        if any(shift):
            label += ' · 偏移 ' + ' '.join(f'{n:g}' for n in shift)
        return (center, grid, shift), label
    except (KeyError, ValueError, TypeError, IndexError, ArithmeticError):
        return None, '待核对'


def compare(policy, old, report):
    new = report['files']
    wave = 'WAVECAR' in policy['required_files']
    charge = 'CHGCAR' in policy['required_files']
    before = incar_text.parse(text(old['INCAR']))[0]
    after = incar_text.parse(text(new['INCAR']))[0]
    rows, warnings, differences = [], [], []

    def row(field, a, b, status):
        rows.append(dict(field=field, before=a, after=b, status=status))

    previous, a = sampling(old)
    current, b = sampling(new)
    same = previous == current if previous and current else None
    row('k 点', a, b, '待核对' if same is None else '输入采样一致' if same else '建议停用 WAVECAR' if wave else '允许换网格')
    if charge and not wave and same is False:
        warnings.append('k 点采样已变化，读取 CHGCAR 允许更换网格或切换到能带路径。')
    if wave and not same:
        reason = '尚不能核对' if same is None else '不同'
        warnings.append(f'k 点采样{reason}（{a} → {b}），WAVECAR 可能无法复用，建议仅用 CHGCAR 或重新初始化。')
    from .source_contracts import MODEL_TAGS, enabled
    def normalized(tags, key):
        raw = tags.get(key)
        if raw is None:
            return None
        val = incar_text.semantic(key, raw)
        return ' '.join(val.upper().split())
    for key in ('NBANDS', *MODEL_TAGS, 'ISYM', 'SYMPREC'):
        a, b = normalized(before, key), normalized(after, key)
        if a is None and b is None and key not in ('NBANDS', 'ENCUT', 'ISPIN', 'LSORBIT', 'LDAU'):
            continue
        same = a == b
        status = '未显式设置' if a is None and b is None else '一致' if same else '有差异'
        if key == 'NBANDS' and (a is None or b is None):
            status = '实际值待核对'
        row(key, a, b, status)
        if same:
            continue
        if key in ('NBANDS', 'ISYM', 'SYMPREC') and not wave:
            continue
        differences.append(f'{key}：来源 {a or "未设置"} → 本次 {b or "未设置"}')
        if key == 'NBANDS':
            warnings.append('NBANDS 设置不同，实际带数还受并行分组影响，WAVECAR 可能无法读取。')
        if wave and key in ('ISYM', 'SYMPREC', 'LSORBIT', 'LNONCOLLINEAR', 'ISPIN', 'MAGMOM'):
            warnings.append('自旋或对称性设置改变，请核对波函数的自旋通道和实际不可约 k 点。')
    if charge and any(enabled(tags.get('LDAU','').upper()) for tags in (before, after)):
        channels = [int(x) for tags in (before, after) for x in re.findall(r'(?<![-\d])[123](?![\d*])', tags.get('LDAUL',''))]
        needed = max(channels, default=0)*2
        try:
            limit = int(before.get('LMAXMIX','2'))
        except ValueError:
            limit = None
            warnings.append('来源 LMAXMIX 无法解析，请核对 +U 电荷分量。')
        if needed and limit is not None and limit < needed:
            warnings.append(f'来源 SCF 的 LMAXMIX 低于 {needed}，CHGCAR 可能缺少 +U 分量。仅提高下游设置无法补回。')
    if wave and after.get('ISTART') == '2' and any(before.get(k)!=after.get(k) for k in ('ISIF','ENCUT','PREC')):
        warnings.append('ISTART=2 对应变胞优化连续续算，ISIF、ENCUT 或 PREC 已改变，请核对基组。')
    if charge and any(before.get(k)!=after.get(k) for k in ('ISPIN','LSORBIT','LNONCOLLINEAR','SAXIS','MAGMOM')):
        warnings.append('读取已有磁化密度时 MAGMOM 不会重新设置磁矩，请核对 SAXIS 和自旋设置。')
    return dict(blockers=[], differences=differences, warnings=list(dict.fromkeys(warnings)), checks=rows,
                suggest_charge_only=wave and (previous is None or previous != current or before.get('NBANDS')!=after.get('NBANDS')))
