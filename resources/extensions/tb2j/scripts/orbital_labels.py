"""Native TB2J orbital and Wannier indices only."""
import re

def block(text,name):
    match=re.search(r'^\s*begin\s+'+name+r'\s*\n(.*?)^\s*end\s+'+name+r'\s*$',text,re.M|re.S|re.I)
    return match.group(1).strip() if match else ''


def clean(text):
    return '\n'.join(re.split(r'[!#]',line,1)[0].strip() for line in text.splitlines())


def exchange_symbols(full):
    atoms={}
    for row in full['exchange']:
        for end in ('i','j'):atoms[row['atom_'+end]]=row['symbol_'+end]
    return atoms


def metadata(source,full,bounds,options,atoms=None):
    if atoms is None:atoms=exchange_symbols(full)
    basis_path=source/'TB2J_results/assigned_basis.txt'
    basis=basis_path.read_text() if basis_path.is_file() else ''
    result={'atoms':[{'index':i,'symbol':s,'orbitals':bounds.get(i,0)} for i,s in sorted(atoms.items())],'basis_text':basis,'basis_rows':[],'label_notes':[]}
    try:result['basis_rows']=assigned_indices(source,full,bounds,atoms)
    except (OSError,ValueError) as exc:result['label_notes'].append('原始编号关联不可用：'+str(exc))
    return result

def assigned_indices(source,full,bounds,atoms=None):
    """Resolve native orb→WF independently of initial angular-projector guesses."""
    wins=sorted((source/'model').glob('*.win'));path=source/'TB2J_results/assigned_basis.txt'
    if not wins or not path.is_file():return []
    text=clean(wins[0].read_text());structure_atoms=block(text,'atoms_cart') or block(text,'atoms_frac')
    symbols=[m[1] for line in structure_atoms.splitlines() for m in [re.match(r'^([A-Z][a-z]?)(?:\d*)\s+[-+.0-9]',line)] if m];counts={};sites={}
    for i,s in enumerate(symbols,1):counts[s]=counts.get(s,0)+1;sites[s+str(counts[s])]=i
    count=re.search(r'^\s*num_wann\s*[:=]\s*(\d+)',text,re.M|re.I)
    if not count:return []
    n=int(count[1]);rows=[];seen=set();local=set()
    for line in path.read_text().splitlines():
        m=re.fullmatch(r'\s*([A-Z][a-z]?\d+)\|orb_(\d+)\s+(\d+)\s*',line)
        if not m or m[1] not in sites:raise ValueError('assigned_basis不能对应冻结原子与WF')
        atom=sites[m[1]];oi=int(m[2]);wf=int(m[3])
        if wf in seen or not 1<=wf<=n or oi<1 or (atom,oi) in local:raise ValueError('assigned_basis编号重复或越界')
        seen.add(wf);local.add((atom,oi));rows.append({'atom_index':atom,'orbital_index':oi,'wannier_index':wf})
    if atoms is None:atoms=exchange_symbols(full)
    if any(not 1<=ai<=len(symbols) or symbols[ai-1]!=symbol for ai,symbol in atoms.items()):
        raise ValueError('assigned_basis结构与交换原子不符')
    for atom,size in bounds.items():
        indices=sorted(r['orbital_index'] for r in rows if r['atom_index']==atom)
        if indices!=list(range(1,size+1)):raise ValueError('assigned_basis与轨道矩阵维度不符')
    return [r for r in rows if r['atom_index'] in bounds]
