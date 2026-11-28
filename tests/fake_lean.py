"""Stand-in for `lake env lean FILE` in tests: prints what Lean would print for #print axioms."""
import re
import sys

path = sys.argv[1]
text = open(path, encoding='utf-8').read()
if 'ERROR' in text:
    print(f'{path}:3:4: error: unknown identifier')
    sys.exit(1)
for name in re.findall(r'^#print axioms (\S+)', text, re.M):
    if 'sorry' in text:
        print(f"{path}:1:0: warning: declaration uses 'sorry'")
        print(f"'{name}' depends on axioms: [sorryAx]")
    elif 'native_decide' in text:
        print(f"'{name}' depends on axioms: [propext, Lean.ofReduceBool]")
    elif 'NOAX' in text:
        print(f"'{name}' does not depend on any axioms")
    else:
        print(f"'{name}' depends on axioms: [propext,\n Classical.choice,\n Quot.sound]")
