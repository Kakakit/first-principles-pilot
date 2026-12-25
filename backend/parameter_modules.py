"""Validate the settings shared by all INCAR editors."""
import re

from . import parameter_catalog


def validate(library):
    def require(ok):
        if not ok:
            raise ValueError('参数模块配置格式无效，请重新加载全局设置')
    def strings(items):
        return isinstance(items, list) and all(isinstance(i, str) and i.strip() for i in items)
    def tag(s):
        return isinstance(s, str) and re.fullmatch(r'[A-Z][A-Z0-9_]*', s)
    require(isinstance(library, dict) and set(library) - {'templates'} == {'modules', 'fields', 'stages'})
    modules, fields, stages = (library[k] for k in ('modules', 'fields', 'stages'))
    require(isinstance(modules, list) and isinstance(fields, dict) and isinstance(stages, dict))
    templates = library.get('templates', [])
    require(isinstance(templates, list) and len(templates) <= 20)
    names = set()
    for item in templates:
        require(isinstance(item, dict) and set(item) == {'name', 'incar'})
        name, incar = item['name'], item['incar']
        require(strings([name, incar]) and len(name) <= 80 and name.strip() not in names)
        require('\0' not in incar and len(incar.encode('utf-8')) <= 262144)
        names.add(name.strip())
    ids = set()
    for m in modules:
        require(isinstance(m, dict) and strings([m.get('id'), m.get('name')]) and m['id'] not in ids)
        require(not m['id'].startswith('system:'))
        require(strings(m.get('tags')) and all(tag(t) for t in m['tags']))
        ids.add(m['id'])
    for key, field in fields.items():
        require(tag(key) and isinstance(field, dict) and field.get('tag') == key and strings([field.get('label')]))
        require(field.get('kind') in ('text', 'list', 'boolean') and isinstance(field.get('choices'), list))
        require(all(isinstance(pair, list) and len(pair) == 2 and all(isinstance(s, str) for s in pair) for pair in field['choices']))
        if field['kind'] == 'list':
            require(field['choices'] and all(strings(pair) for pair in field['choices']))
    system_keys = set('012345')
    module_ids = ids | {'system:' + key for key in system_keys}
    member_keys = system_keys | {'custom:' + key for key in ids}
    for stage, layout in stages.items():
        require(stage in ('dos', 'bands', 'relax', 'scf', 'vasp-wannier') and isinstance(layout, dict))
        require(strings(layout.get('shown')) and set(layout['shown']) <= ids)
        require(strings(layout.get('hidden')) and set(layout['hidden']) <= system_keys)
        defaults = layout.get('defaults', {})
        require(isinstance(defaults, dict) and len(defaults) <= 100)
        for key, value in defaults.items():
            try:
                parameter_catalog.validate_value(key, value)
                applies = parameter_catalog.DEFINITIONS.get(key, {}).get('applies_to')
                if applies and stage not in applies:
                    raise ValueError('不适用于此阶段')
            except ValueError as exc:
                raise ValueError(f'{stage} · {key} 默认值无效，{exc}') from exc
        order = layout.get('order', [])
        require(strings(order) and len(order) == len(set(order)) and set(order) <= module_ids)
        members = layout.get('members', {})
        require(isinstance(members, dict))
        for key, tags in members.items():
            require(key in member_keys and strings(tags) and all(tag(t) for t in tags) and len(tags) == len(set(tags)))
    return library
