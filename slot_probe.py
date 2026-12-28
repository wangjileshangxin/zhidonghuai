"""只读诊断：拍下智赢当前商品的主图区，用来判读橙框含义。

不点击、不粘贴、不写智赢数据库，只做截图和读取控件坐标。
用于解决 erp_return「主图数量或橙框状态与原始任务不符」的取证问题。
"""
import argparse, json, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'data' / 'slot_probe'


def recent_worker(seconds=90):
    logs = ROOT / 'data' / 'worker_logs'
    if not logs.exists():
        return None
    newest = max((p.stat().st_mtime for p in logs.glob('*.log')), default=0)
    return newest if newest and (time.time() - newest) < seconds else None


def main():
    ap = argparse.ArgumentParser(description='只读采集智赢主图区截图')
    ap.add_argument('--product', default='', help='期望的商品编号；不符则停止')
    ap.add_argument('--force', action='store_true', help='忽略"任务可能正在运行"的提醒')
    a = ap.parse_args()

    if recent_worker() and not a.force:
        print('检测到 90 秒内有单步任务日志，可能有流程正在运行。')
        print('请等当前流程结束再取证；确需立即取证可加 --force。')
        return 3

    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    import win32gui as g
    from PIL import ImageGrab
    from copy_native_v39 import ERP

    try:
        e = ERP(ROOT)
    except Exception as ex:
        print('无法绑定智赢窗口：' + str(ex)[:300])
        print('请确认：智赢已登录、窗口标题为「分销系统」、已打开唯一一个商品详情。')
        return 2

    pid = e.product_id
    if not pid:
        print('未读到当前商品编号，请先在智赢打开商品详情。')
        return 2
    if a.product and pid != a.product:
        print('当前商品是 %s，与期望 %s 不符；未采集。' % (pid, a.product))
        return 2

    OUT.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    report = {'product_id': pid, 'captured_at': time.strftime('%Y-%m-%dT%H:%M:%S'),
              'window_title': g.GetWindowText(e.h), 'window_rect': list(g.GetWindowRect(e.h)),
              'epic_rect': None, 'epic_children': [], 'shots': []}

    epic = None
    try:
        e.ensure_visible('epic', 'ZYing.UI.EPic')
    except Exception as ex:
        print('主图区滚动定位失败：' + str(ex)[:200])
    try:
        _, rows, _ = e.nodes()
    except Exception as ex:
        print('读取控件失败：' + str(ex)[:200])
        rows = []

    for n in rows:
        if n.get('aid') == 'epic' and n.get('type') == 'ZYing.UI.EPic':
            epic = n
            break
    if epic:
        report['epic_rect'] = epic['rect']
        l, t, r, b = epic['rect']
        for n in rows:
            x, y, x2, y2 = n['rect']
            if x2 - x <= 0 or y2 - y <= 0:
                continue
            if l <= x and x2 <= r and t <= y and y2 <= b:
                report['epic_children'].append(
                    {'aid': n.get('aid'), 'type': n.get('type'), 'rect': n['rect'],
                     'w': x2 - x, 'h': y2 - y, 'enabled': n.get('enabled')})

    def shot(name, box):
        try:
            im = ImageGrab.grab(bbox=tuple(box), all_screens=True)
        except Exception as ex:
            print('截图失败（%s）：%s' % (name, str(ex)[:200]))
            return
        path = OUT / ('%s_%s_%s.png' % (pid, stamp, name))
        im.save(path)
        report['shots'].append({'name': name, 'path': str(path), 'size': list(im.size)})
        print('已保存截图：' + str(path))

    shot('window', report['window_rect'])
    if report['epic_rect']:
        shot('epic', report['epic_rect'])

    path = OUT / ('%s_%s_report.json' % (pid, stamp))
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('已保存报告：' + str(path))
    print('商品 %s：主图区控件 %d 个。本探针未点击任何位置。' % (pid, len(report['epic_children'])))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
