import sys
sys.path.insert(0, "F:\\Tuan-CLI")
from tuan_cli.tools.code_diagram import class_diagram, sequence_diagram, flow_diagram

SRC = '''\
class Animal:
    def __init__(self, name: str):
        self.name = name
    def speak(self) -> str:
        return "..."

class Dog(Animal):
    def speak(self) -> str:
        self.fetch()
        return "woof"
    def fetch(self) -> str:
        return "ball"
'''

c = class_diagram(SRC)
assert "classDiagram" in c and "class Animal" in c and "class Dog" in c, c
assert "+speak() str" in c, c
assert "Dog <|-- Animal" in c, c
print("[PASS] class_diagram")

s = sequence_diagram(SRC, "fetch")
assert "sequenceDiagram" in s and "fetch" in s, s
print("[PASS] sequence_diagram")

f = flow_diagram("def f(x):\n    if x>0:\n        return 1\n    else:\n        return 0\n", "f")
assert "flowchart TD" in f and "if" in f and "cond" in f, f
print("[PASS] flow_diagram")

import tempfile, os
d = tempfile.mkdtemp()
with open(os.path.join(d, "a.py"), "w", encoding="utf-8") as fh:
    fh.write("import os\nimport json\n")
with open(os.path.join(d, "b.py"), "w", encoding="utf-8") as fh:
    fh.write("import os\n")
from pathlib import Path
from tuan_cli.tools.code_diagram import architecture_diagram
a = architecture_diagram(Path(d))
assert "flowchart LR" in a and "os" in a, a
print("[PASS] architecture_diagram")
print("ALL PASS")
