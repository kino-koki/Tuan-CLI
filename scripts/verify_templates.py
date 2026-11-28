from tuan_cli.web.mh_templates import list_templates, get_template
from tuan_cli.web.code_anim_render import validate_project

tpl = list_templates()
print("模板数:", len(tpl))
for t in tpl:
    print(f"  - {t['id']}: {t['name']} {t['resolution']} {t['duration']}s")

for tid in ["product_intro", "code_showcase", "data_report", "youtube_short", "demo_reel"]:
    proj = get_template(tid, "测试项目")
    err = validate_project(proj)
    status = "[ok]" if err is None else f"[fail] {err}"
    print(f"{status} {tid}: {proj['width']}x{proj['height']} {proj['duration']}s {len(proj['nodes'])} 节点")
