"""Small, replaceable memory package beside the executable; no silent fallback."""
import json
import sys
from pathlib import Path

MEMORY = Path(__file__).resolve().parents[2] if (Path(__file__).resolve().parents[2] / 'manifest.json').exists() else Path(__file__).resolve().parents[3]


def load_package(directory):
    try:
        data = json.loads((Path(directory) / 'build_layouts.json').read_text(encoding='utf-8'))['navigation']
        if data.get('schema') != 1:
            raise ValueError('지원하지 않는 메모리 패키지 버전')
        layouts = data['layouts']
        expected = data['expected']
        if not layouts or len(expected) != 64 or not any(row['sha256'] == expected for row in layouts):
            raise ValueError('지원 빌드와 레이아웃 불일치')
        int(expected, 16)
        for row in layouts:
            if not row['signatures']:
                raise ValueError('메모리 검증 시그니처 누락')
            for address, signature in row['signatures']:
                int(address, 16)
                if not bytes.fromhex(signature):
                    raise ValueError('빈 메모리 검증 시그니처')
            for old, new in row['rvas'].items():
                int(old, 16); int(new, 16)
        offsets = data['player_offsets']
        required = ('context', 'manager', 'own_handle', 'component', 'controller', 'position', 'camera', 'yaw', 'pitch', 'cursor')
        offsets = {key: int(offsets[key], 16) for key in required}
        if any(not 0 <= value <= 0x100000 for value in offsets.values()):
            raise ValueError('멤버 오프셋 범위 오류')
        return expected, layouts, offsets
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError('memory 폴더를 확인하세요 · ' + str(exc)) from exc


EXPECTED, LAYOUTS, PLAYER_OFFSETS = load_package(MEMORY)
