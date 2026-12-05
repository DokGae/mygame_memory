"""Read-only navigation diagnostics using the exact consumer implementation."""
import json
from pathlib import Path
import threading
import time
from . import Live, player_state


def wrap(native_check):
    if getattr(native_check, '_shared_navigation', False):
        return native_check

    class PatchCheck:
        _shared_navigation = True

        def __init__(self, *args, **kwargs):
            self._native = native_check(*args, **kwargs)
            self._result = None
            self._worker = threading.Thread(target=self._sample, daemon=True)
            self._worker.start()

        def _sample(self):
            live = None
            try:
                live = Live()
                value = player_state(live)
                self._result = {'status': 'readable', 'value': value, 'pid': live.pid,
                                'sha256': live.sha, 'layout': getattr(live,'layout',{}).get('name'),
                                'known_hash': getattr(live,'known_hash',None), 'layout_verified': getattr(live,'layout_verified',False),
                                'compatibility_policy': 'code_signatures_and_validated_reads', 'sampled_at': time.time(), 'behavior_verified': False}
            except Exception as error:
                self._result = {'status': 'unverified', 'value': None, 'detail': str(error),
                                'sampled_at': time.time(), 'behavior_verified': False}
            finally:
                if live is not None:
                    live.close()

        def snapshot(self):
            report = json.loads(self._native.snapshot())
            result = self._result
            if result is None:
                report['done'] = False
                return json.dumps(report, ensure_ascii=False)
            report['navigation'] = result
            readable = result['status'] == 'readable'
            value = result.get('value') or {}
            for row in report.get('checks', []):
                if row['id'] not in ('navigation', 'mount'):
                    continue
                if row['id'] == 'navigation':
                    row['value'] = {key: value.get(key) for key in ('owner', 'yaw', 'pitch', 'cursor', 'validation')} if readable else None
                    if readable:row['value']['compatibility']={key:result.get(key) for key in ('layout','known_hash','layout_verified','compatibility_policy')}
                    ok = readable
                else:
                    row['value'] = {'mounted': value.get('mounted'), 'detail': value.get('mount_detail')} if readable else None
                    ok = readable and value.get('mounted') is not None
                row['status'] = 'pass' if ok else 'check'
                row['verification'] = 'structure_only' if ok else 'unverified'
                row['detail'] = ('현재값 확인 · 실제 이동/카메라 복원/탑승 전환은 미검증' if ok
                                 else result.get('detail', value.get('mount_detail') or '탑승 상태 미확인'))
            report['summary'] = {status: sum(row.get('status') == status for row in report.get('checks', []))
                                 for status in ('pass', 'check', 'fail')}
            return json.dumps(report, ensure_ascii=False)

        def save_report(self, path):
            if not Path(path).is_absolute():
                raise ValueError('report path must be absolute')
            report = json.loads(self.snapshot())
            if not report.get('done'):
                raise ValueError('전체 점검이 끝난 뒤 저장하세요.')
            Path(path).write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')

        def close(self):
            self._native.close()
            self._worker.join(timeout=2)

        def __getattr__(self, name):
            return getattr(self._native, name)

    return PatchCheck
