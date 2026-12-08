"""Check the file contracts used by the workbench without executing a package."""
from pathlib import Path


def require_file(folder, name):
    path = Path(name)
    if path.is_absolute() or '..' in path.parts or not (folder/path).is_file():
        raise ValueError(f'{folder.name}: 包内文件不存在或路径无效 {name}')


def validate(folder, manifest, manifests):
    if not (folder/'extension.manifest.json').is_file():
        if manifest['schema'] != 'fpilot.extension.v1' or not manifest.get('entrypoints'):
            raise ValueError(f'{folder.name}: 旧版 CLI 清单缺少入口')
        for entry in manifest['entrypoints']:
            require_file(folder, entry['path'])
        return
    if manifest['schema'] != 'fpilot.extension.v2' or manifest['id'] != folder.name:
        raise ValueError(f'{folder.name}: 包目录、协议版本和 manifest ID 不匹配')
    require_file(folder, manifest['entrypoint'])
    for fixture in manifest['fixtures']:
        require_file(folder, fixture)
    if manifest.get('presentation'):
        require_file(folder, manifest['presentation']['entrypoint'])
    ui = manifest['ui_schema']
    rules = ui.get('ui:projectArtifacts', [])
    if 'ui:projectArtifact' in ui:
        if 'ui:projectArtifacts' in ui:
            raise ValueError(f'{folder.name}: 单报告与多报告声明不能混用')
        rules = [ui['ui:projectArtifact']]
    seen = set()
    for rule in rules:
        field = rule['field']
        schema = manifest['options_schema']['properties'].get(field, {})
        if field in seen or schema.get('type') != 'string' or schema.get('format') != 'data-url':
            raise ValueError(f'{folder.name}: 报告角色 {field} 须对应独立的文件选项')
        seen.add(field)
        producer = manifests.get(rule['producer'])
        if producer is not None and producer['schema'] != 'fpilot.extension.v2':
            raise ValueError(f'{folder.name}: 报告生产者使用旧版 CLI，无法从工作台接续')
        path = Path(rule['path'])
        if not path.parts or path.is_absolute() or '..' in path.parts or rule['match'] not in ('project', 'same_sources'):
            raise ValueError(f'{folder.name}: {field} 的报告文件或匹配范围无效')
