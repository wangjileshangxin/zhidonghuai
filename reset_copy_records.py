"""Reset local copy task history without touching saved ERP text or images."""
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
import os
import sys
import uuid

ROOT = Path(__file__).resolve().parent
TARGETS = (
    ('copy_history', True),
    ('amazon_copy_result.json', False),
    ('copy_test_history', True),
    ('amazon_copy_test_result.json', False),
)
BACKUPS = 'copy_reset_backups'


def _check_path(path):
    if path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
        raise RuntimeError(f'为防止移动其他位置的数据，停止：{path}')


def reset(root, confirm=lambda paths: False):
    root = Path(root).resolve()
    data = root / 'data'
    if not (root / 'workflow_console.py').is_file() or not (root / 'copy_task_router.py').is_file() or not (root / 'workbench_visibility.py').is_file() or not data.is_dir():
        raise RuntimeError('请将两个清理文件放在智赢自动化工作台主目录（start_workbench.bat 所在位置）。')
    _check_path(data)
    from workbench_visibility import InstanceLock
    with ExitStack() as stack:
        for name in ('workbench_gui.lock', 'workbench_batch.lock', 'workbench_copy.lock'):
            _check_path(data / name)
            stack.enter_context(InstanceLock(data / name))
        paths = []
        for name, is_dir in TARGETS:
            p = data / name
            _check_path(p)
            if not p.exists():
                continue
            if not (p.is_dir() if is_dir else p.is_file()):
                raise RuntimeError(f'记录类型异常，未清理：{p}')
            paths.append(p)
        if not paths:
            return 'empty', None, []
        if not confirm(paths):
            return 'cancelled', None, []
        base = data / BACKUPS
        _check_path(base)
        backup = base / (datetime.now().strftime('%Y%m%d_%H%M%S') + '_' + uuid.uuid4().hex[:8])
        backup.mkdir(parents=True, exist_ok=False)
        moved = []
        try:
            for p in paths:
                # Same volume, original path is removed only on a successful rename.
                os.rename(p, backup / p.name)
                moved.append(p)
            if any(p.exists() for p in paths) or not all((backup / p.name).exists() for p in paths):
                raise RuntimeError('无法确认所有任务记录已转移。')
        except BaseException as exc:
            failures = []
            for p in reversed(moved):
                try:
                    if p.exists():
                        raise RuntimeError('原位置已有新文件，不能覆盖')
                    os.rename(backup / p.name, p)
                except Exception:
                    failures.append(p.name)
            if failures:
                raise RuntimeError(f'清理中断，部分备份尚未恢复：{backup}；请勿启动工作台，先核对：{failures}') from exc
            try:
                backup.rmdir()
            except OSError:
                pass
            raise RuntimeError('清理未完成，已恢复原有记录。') from exc
        return 'reset', backup, [p.name for p in moved]


def main():
    print('智赢工作台 · 本地文案任务重置')
    print('不删除ERP商品文字、图片、原文采集档案、提示词或固定对话。')
    print('重置之后，旧商品会被视为新任务。再次运行可能覆盖原文案并提交。')
    def confirm(paths):
        print('\n将移入备份目录：')
        for p in paths:
            print('  ' + p.name)
        print('\n确认豆包当前没有仍在生成的文案，再输入 RESET 并回车。')
        return input('输入 RESET 确认（其他输入取消）：').strip().upper() == 'RESET'
    try:
        status, backup, names = reset(ROOT, confirm)
        if status == 'empty':
            print('\n本地文案任务记录已经为空，无需清理。')
        elif status == 'cancelled':
            print('\n已取消，记录未修改。')
        else:
            print(f'\n清理成功！共归档 {len(names)} 项记录。')
            print(f'备份位置：{backup}')
            print('可以重新启动工作台，点击“文案：一键处理当前商品”。')
        return 0
    except Exception as exc:
        print('\n未完成清理：' + str(exc))
        print('请先关闭工作台，等待所有任务结束，再检查后重试。')
        return 1


if __name__ == '__main__':
    sys.exit(main())
