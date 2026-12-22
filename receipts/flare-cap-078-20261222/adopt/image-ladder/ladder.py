import json, sys
sys.path.insert(0, "/home/nvidia/b12x-flare/scripts"); sys.path.insert(0, sys.argv[1])
import flare_vision_smoke as s
card = s.contract()
rows = [s.timing(f"readme-ladder-20261222c-{i}", size, card["limits"]) for i, size in enumerate(s.SIZES)]
print(json.dumps(rows))
