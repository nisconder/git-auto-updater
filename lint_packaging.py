"""Check the two installed commands without importing or running setup.py."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent
COMMANDS = {"git-auto-updater": "git_auto_updater", "git-multi-updater": "git_multi_updater"}


def check(root):
    tree = ast.parse((root / "setup.py").read_text(encoding="utf-8"))
    calls = [n.value for n in tree.body if isinstance(n, ast.Expr)
             and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name)
             and n.value.func.id == "setup"]
    if len(calls) != 1:
        raise ValueError("setup.py: expected one setup()")
    args = {k.arg: k.value for k in calls[0].keywords}
    modules = set(ast.literal_eval(args["py_modules"]))
    entries = ast.literal_eval(args["entry_points"])["console_scripts"]
    dest = root / ast.literal_eval(args["package_dir"])[""]
    for name in set(COMMANDS.values()) | {"git_updater_core"}:
        if name not in modules:
            raise ValueError("setup.py: missing py_modules entry " + name)
    for name in modules:
        if not (dest / (name + ".py")).is_file():
            raise ValueError("setup.py: missing module file " + name)
    for command, module in COMMANDS.items():
        targets = [e.partition("=")[2].strip() for e in entries if e.partition("=")[0].strip() == command]
        if targets != [module + ":main"]:
            raise ValueError("setup.py: check console_scripts for " + command)
        path = dest / (module + ".py")
        if not any(isinstance(n, ast.FunctionDef) and n.name == "main"
                   for n in ast.parse(path.read_text(encoding="utf-8")).body):
            raise ValueError(str(path) + ": missing main()")


if __name__ == "__main__":
    try:
        check(ROOT)
    except (ValueError, KeyError, OSError) as error:
        raise SystemExit(str(error))
    print("Packaging: both commands and shared core are present.")
