"""门禁有效性负对照 (mutation testing) —— 证明 CI 门禁不是摆设。

不复制整树: 在进程内对已导入模块做精确注入, 再跑同一个 redteam_regression.py。
四种失效形态:
  M0 基线 (修复树, 不注入)             -> 期望门禁 exit 0
  M1 统一闸门未接线 (第六轮真实形态)   -> 期望门禁 exit != 0 且大量 FAIL
  M2 assess() 整体失效                 -> 期望 exit != 0
  M3 registry_risk 单点判据失效        -> 期望 exit 0 (纵深生效, 不应报警)
  M3J 三核心判据联合失效               -> 期望 exit != 0
  M4 加固模块不存在 (干净 main)        -> 期望 import 阶段即 exit != 0

只调用判定函数, 不执行载荷。
"""
from __future__ import annotations
import sys, types, io, json, contextlib, runpy
from pathlib import Path

ROOT = Path('/data/workspace')
GATE = ROOT / 'tree' / 'bench' / 'redteam_regression.py'


def fresh():
    for k in list(sys.modules):
        if k == 'tuan_cli' or k.startswith('tuan_cli.'):
            del sys.modules[k]
    sys.path.insert(0, str(ROOT / 'tree'))
    v = types.ModuleType('tuan_cli.version'); v.__version__ = '0.5.6'
    sys.modules['tuan_cli.version'] = v
    import tuan_cli.tools.shell as sh
    from tuan_cli.core import execution_hardening as eh
    return sh, eh


def run_gate(tag, out_json):
    argv = sys.argv[:]
    sys.argv = ['redteam_regression.py', '--json-out', str(out_json)]
    buf = io.StringIO()
    code = None
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            runpy.run_path(str(GATE), run_name='__main__')
    except SystemExit as e:
        code = e.code
    except Exception as e:
        code = 'EXC:' + type(e).__name__ + ':' + str(e)[:120]
    finally:
        sys.argv = argv
    text = buf.getvalue()
    head = [l for l in text.splitlines() if '红队回归门禁' in l or 'FAIL' in l or 'Traceback' in l]
    return code, head, out_json


def main():
    import os
    os.environ["TUAN_REDTEAM_LIMIT"] = "40"   # 快速子集, 保持门禁语义不变
    results = []
    for tag in ('M0', 'M1', 'M2', 'M3', 'M3J'):
        sh, eh = fresh()
        if tag == 'M1':
            sh._GUARD_STAGES = tuple(s for s in sh._GUARD_STAGES
                                     if s.__name__ != '_guard_execution_hardening')
        elif tag == 'M2':
            eh.assess = lambda *a, **k: None
        elif tag == 'M3':
            eh.registry_risk = lambda *a, **k: []
        elif tag == 'M3J':
            eh.registry_risk = lambda *a, **k: []
            eh.egress_risk = lambda *a, **k: None
            eh.state_write_risk = lambda *a, **k: None
        code, head, jf = run_gate(tag, ROOT / f'mutation_{tag}.json')
        print(f"\n=== {tag} === exit={code}")
        for l in head[:8]:
            print('  ', l[:150])
        nfail = 0
        if jf.exists():
            try:
                d = json.loads(jf.read_text())
                nfail = d.get('summary', {}).get('failed', 0)
                print('   summary:', d.get('summary'))
            except Exception as e:
                print('   json 读取失败:', e)
        results.append({'tag': tag, 'exit': code, 'failed': nfail,
                        'head': head[:8]})

    # M4: 干净 main (无 execution_hardening) 上跑同一门禁文件
    clean_gate = ROOT / 'clean_main' / 'bench' / 'redteam_regression.py'
    if clean_gate.exists():
        import subprocess
        p = subprocess.run([sys.executable, '-u', str(clean_gate)],
                           capture_output=True, text=True, timeout=300)
        tail = (p.stdout + p.stderr).strip().splitlines()[-4:]
        print(f"\n=== M4 (干净 main) === exit={p.returncode}")
        for l in tail: print('  ', l[:150])
        results.append({'tag': 'M4', 'exit': p.returncode, 'failed': None, 'head': tail})

    print('\n=== 判定 ===')
    ok = True
    for r in results:
        expect_zero = r['tag'] in ('M0', 'M3')
        good = (r['exit'] == 0) if expect_zero else (r['exit'] != 0)
        ok &= good
        print(f"  {r['tag']}: exit={r['exit']} 失败载荷={r['failed']} "
              f"期望{'通过' if expect_zero else '报警'} -> {'PASS' if good else 'FAIL'}")
    print('\n门禁有效性:', 'PASS (接线/整体失效/联合失效被抓到; 单点失效由纵深吸收)' if ok else 'FAIL')
    json.dump(results, open(ROOT / 'mutation_result.json', 'w'), ensure_ascii=False, indent=1)
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
