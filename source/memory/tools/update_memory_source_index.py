"""Rebuild the documentation index; does not attach to or read a game process."""
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main():
    lines = [
        '# 메모리 소스 색인', '',
        '`python -m memory.tools.update_memory_source_index`로 현재 소스에서 생성한다. '
        '상수 출현 위치를 찾는 색인이며 주소의 유효성이나 실행 경로를 검증하지 않는다. '
        '숫자에는 RVA·구조 offset·마스크·크기 등이 섞여 있으므로 실제 함수를 읽는다. '
        'Rust는 `#[cfg(test)]` 이전 구현만 수록한다.', '',
        '유지보수 순서는 [메모리 유지보수 안내](MEMORY_MAINTENANCE.md)를 따른다.', '',
        '## 등록된 빌드와 전역 RVA', '',
    ]
    registry = json.loads((ROOT / 'memory/build_layouts.json').read_text(encoding='utf-8'))
    lines += ['두 Rust 구현과 Python 조사 도구가 `memory/build_layouts.json` 한 개를 공유한다.', '']
    for layout in registry['layouts']:
        lines += [f"### {layout['name']}", '', f"SHA-256: `{layout['sha256']}`", '',
                  '| 기준 키 RVA | 빌드 RVA |', '| --- | --- |']
        lines += [f'| `{old}` | `{new}` |' for old, new in layout['rvas'].items()]
        lines += ['', '서명 (실제 빌드 RVA / bytes):', '']
        lines += [f'- `{at}` / `{value}`' for at, value in layout['signatures']]
        lines += ['']
        for name, feature in layout.get('features', {}).items():
            lines += [f'기능별 호환 검사 `{name}` (해시와 독립):', '']
            if feature.get('charge_map_offset'):
                lines += [f"- charge map offset: `{feature['charge_map_offset']}`"]
            lines += [f'- code `{at}` / {len(bytes.fromhex(value))} bytes'
                      for at, value in feature['signatures']]
            lines += [f"- vtable `{at}` / 함수 RVA {', '.join(functions)}"
                      for at, functions in feature['vtables']]
            lines += ['']
    navigation = registry.get('navigation')
    if navigation:
        lines += ['## 경유지 전용 검증 (공통 루트 호환과 별도)', '',
                  'expected는 과거 기준 빌드의 기록이며 실행 허용 목록이 아니다. base_layout의 공용 주소/서명과 추가 경유지 서명을 모두 검사한다. 현재 게임에서의 값/동작 검증은 별도다.', '',
                  '```json', json.dumps(navigation, ensure_ascii=False, indent=2), '```', '']
    paths = set()
    for folder in ('engine/src', 'engine/cube_overlay/src', 'memory/source/engine', 'memory/source/cube_overlay'):
        for path in (ROOT / folder).glob('*.rs'):
            text = path.read_text(encoding='utf-8').split('#[cfg(test)]')[0]
            if folder.startswith('memory/source/') or re.search(r'\b(?:r|self)\.(?:read|pointer|at|address)\(', text) or path.name in ('memory.rs', 'process.rs', 'build_layout.rs', 'diagnostics.rs'):
                paths.add(path)
    paths.update((ROOT / 'memory/source/python/vendor').glob('*memory*.py'))
    paths.update((ROOT / 'memory/source/python/vendor/hidden_cube_radar').glob('*.py'))
    paths.update((ROOT / 'memory/source/python/ion_navigation').glob('*.py'))
    paths.update((ROOT / 'memory/source/cube_tpm').glob('*.rs'))
    lines += ['## 읽기 구현 상수 위치', '']
    for path in sorted(paths):
        rel = path.relative_to(ROOT).as_posix()
        source = path.read_text(encoding='utf-8').split('#[cfg(test)]')[0]
        matches = [(n, row.strip()) for n, row in enumerate(source.splitlines(), 1)
                   if re.search(r'0x[0-9a-fA-F]+', row)]
        lines += [f'### `{rel}`', '', f'[소스 열기](../{rel})', '']
        if matches:
            lines += ['```text'] + [f'{n}: {row}' for n, row in matches] + ['```', '']
        else:
            lines += ['16진 상수 없음. 호출 및 레지스트리 로딩 경로를 확인한다.', '']
    inventory = []
    for path in sorted(paths):
        source = path.read_text(encoding='utf-8').split('#[cfg(test)]')[0]
        inventory.append({'path': path.relative_to(ROOT).as_posix(),
                          'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                          'constants': [{'line': n, 'code': row.strip(), 'values': re.findall(r'0x[0-9a-fA-F]+', row)}
                                        for n, row in enumerate(source.splitlines(), 1) if re.search(r'0x[0-9a-fA-F]+', row)]})
    (ROOT/'memory/source_inventory.json').write_text(json.dumps({'schema':1, 'meaning':'Source constants, not runtime verification', 'fingerprint':hashlib.sha256((json.dumps(inventory,sort_keys=True)+json.dumps(registry,sort_keys=True)).encode()).hexdigest(), 'sources':inventory},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    destination = ROOT / 'docs/MEMORY_SOURCE_INDEX.md'
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text('\n'.join(lines), encoding='utf-8')
    print(f'{destination}: {len(paths)} source files indexed; registry=memory/build_layouts.json')


if __name__ == '__main__':
    main()
