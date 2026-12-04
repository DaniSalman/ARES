import argparse
import importlib.util
from pathlib import Path
p = argparse.ArgumentParser()
p.add_argument('deployment')
a = p.parse_args()
source = Path(a.deployment).resolve() / 'helper.py'
spec = importlib.util.spec_from_file_location('archive_helper', source)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
print(module.archive_label())
