"""开局只复用成功的 UINet 检查；命中时不导入模型、OpenCV 或 ONNX Runtime。"""

from __future__ import annotations

import json
import os
import sys
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

from hiro.bench_bridge import DEFAULT_ALGO, UINET_COMMIT, UINET_TABLES, algo_spec, cache_dir
from hiro.state import master_dir


def _file_stamp(path: Path) -> list | None:
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return [str(path.resolve()), st.st_size, st.st_mtime_ns]


def builtin_uinet() -> bool:
    spec = algo_spec()
    # 外部算法、显式主数据和复杂的模型参数由插件自己解释，不能拿默认 UINet 的结果代替。
    return (
        spec.partition(":")[0] == DEFAULT_ALGO
        and "master=" not in spec
        and "model=" not in spec
        and not os.environ.get("GKBENCH_UINET_MASTER")
        and not os.environ.get("GAKUMAS_MASTER_COMMIT")
    )


def runtime_key(pythonpath: str = "") -> dict | None:
    if not builtin_uinet():
        return None

    master = master_dir.locate().dir
    pointer = master_dir.read_pointer(master)
    if pointer is None or not isinstance(commit := pointer["commit"], str):
        return None
    cache = cache_dir()
    exported = cache / f"uinet-master-{commit[:12]}"
    required = [
        Path(sys.executable),
        Path(__file__),
        Path(__file__).with_name("advisor.py"),
        Path(__file__).with_name("__main__.py"),
        master_dir.engine_root() / "gakumas_exam" / "catalog.py",
        master / "current.json",
        master / str(pointer.get("database") or f"{commit}/catalog.sqlite"),
        *(exported / f"{table}.jsonl" for table in UINET_TABLES),
    ]
    for name in ("gkbench", "gkms_uinet", "onnxruntime", "numpy", "cv2"):
        module = find_spec(name)
        if module is None or module.origin is None:
            return None
        required.append(Path(module.origin))

    files = [_file_stamp(path) for path in required]
    if None in files:
        return None
    if model := os.environ.get("GKMS_UINET_MODEL"):
        models = [_file_stamp(Path(model).expanduser())]
    else:
        name = f"gkms_uinet-{UINET_COMMIT[:12]}"
        models = [_file_stamp(cache / f"{name}{suffix}") for suffix in (".onnx", "-opset18.onnx", "-opset18.sha256")]
    if not any(models[:2]):
        return None

    return {
        "spec": algo_spec(),
        "python": [sys.executable, sys.version, pythonpath],
        "settings": [os.environ.get(k) for k in ("HIRO_BENCH_OBS", "HIRO_BENCH_BUDGET_S")],
        "files": files,
        "models": models,
    }


def is_ready(path: Path, pythonpath: str) -> bool:
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        return isinstance(saved, dict) and saved == runtime_key(pythonpath)
    except (OSError, ValueError):
        return False


def remember_success(path: Path, pythonpath: str) -> None:
    try:
        key = runtime_key(pythonpath)
        if key is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=path.parent) as directory:
            tmp = Path(directory) / path.name
            tmp.write_text(json.dumps(key, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
    except OSError:
        # 缓存写不了时，开局仍使用刚刚跑完的真实检查结果。
        pass
