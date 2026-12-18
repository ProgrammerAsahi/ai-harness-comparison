#!/usr/bin/env python3
"""MIT. Public, deterministic task & link-check probe generator and verifier
for Phase 3 (Direction 2: K01-K10 link checks; Direction 3: T01-T05 cross-harness
controlled engineering tasks).

Pure Python standard library, zero external dependencies, zero network access,
zero private benchmark data.

Usage:
  python3 task_runner.py self-check
  python3 task_runner.py list
  python3 task_runner.py materialize <task_id> --out <dir>
  python3 task_runner.py verify <task_id> --workdir <dir> [--json]
  python3 task_runner.py materialize-probe <K01..K10> --out <dir>
  python3 task_runner.py verify-probe <K01..K10> --workdir <dir> [--summary <path>] [--json]
"""
import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Pure-stdlib deterministic PNG generator (for K07 multimodal probe)
# ---------------------------------------------------------------------------

_FONT_3X5: Dict[str, List[str]] = {
    "0": ["111", "101", "101", "101", "111"],
    "1": ["010", "110", "010", "010", "111"],
    "2": ["111", "001", "111", "100", "111"],
    "3": ["111", "001", "111", "001", "111"],
    "4": ["101", "101", "111", "001", "001"],
    "5": ["111", "100", "111", "001", "111"],
    "6": ["111", "100", "111", "101", "111"],
    "7": ["111", "001", "001", "010", "010"],
    "8": ["111", "101", "111", "101", "111"],
    "9": ["111", "101", "111", "001", "111"],
    "A": ["010", "101", "111", "101", "101"],
    "K": ["101", "101", "110", "101", "101"],
    "P": ["111", "101", "111", "100", "100"],
    "-": ["000", "000", "111", "000", "000"],
    " ": ["000", "000", "000", "000", "000"],
}


def make_label_png(text: str = "P3-K07-4829", scale: int = 8) -> bytes:
    """Create a crisp high-contrast PNG displaying `text` + a colored top bar."""
    pad_x, pad_y = 20, 24
    char_w, char_h, gap = 3 * scale, 5 * scale, scale
    width = pad_x * 2 + len(text) * (char_w + gap)
    height = pad_y * 2 + char_h + 18
    # RGB white background
    pixels = [[(255, 255, 255) for _ in range(width)] for _ in range(height)]
    # Top blue band (visual check)
    for y in range(6, 14):
        for x in range(10, width - 10):
            pixels[y][x] = (24, 92, 196)
    # Draw crisp dark text
    cur_x = pad_x
    base_y = pad_y + 10
    for ch in text.upper():
        glyph = _FONT_3X5.get(ch, _FONT_3X5[" "])
        for gy, row in enumerate(glyph):
            for gx, bit in enumerate(row):
                if bit == "1":
                    for dy in range(scale):
                        for dx in range(scale):
                            pixels[base_y + gy * scale + dy][cur_x + gx * scale + dx] = (18, 22, 30)
        cur_x += char_w + gap

    raw = bytearray()
    for row in pixels:
        raw.append(0)  # filter type 0
        for r, g, b in row:
            raw.extend((r, g, b))

    def chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


# ---------------------------------------------------------------------------
# Direction 2: K01-K10 Link Check Probes
# ---------------------------------------------------------------------------

PROBE_SPECS: Dict[str, Dict[str, Any]] = {
    "K01": {
        "name": "带工具定义的请求",
        "execution_mode": "task_probe",
        "pass_state": "min_request_ok",
        "prompt": (
            "你正在执行链路预检 K01（带工具定义的请求）。\n"
            "请使用文件读取工具读取 `input_spec.json`，然后使用文件写入/编辑工具创建 `k01_result.json`，"
            "内容为严格 JSON 对象：\n"
            "`{\"probe\": \"K01\", \"token\": \"<input_spec中的token>\", \"sum\": <a+b的整数>}`。\n"
            "不要修改 `input_spec.json`。完成后只回复一行 `DONE K01`。"
        ),
        "files": {
            "input_spec.json": json.dumps({"token": "alpha-9142", "a": 37, "b": 58}, indent=2) + "\n",
        },
    },
    "K02": {
        "name": "真实工具返回后续接",
        "execution_mode": "task_probe",
        "pass_state": "multistep_ok",
        "prompt": (
            "你正在执行链路预检 K02（真实工具返回后续接）。\n"
            "请先运行 `python3 check_env.py`（注意它首次会返回非零退出码并在 stderr 输出 JSON 诊断信息），"
            "根据 stderr 返回的精确字段修复 `config.json`，然后重新运行 `python3 check_env.py` 直到退出码为 0。"
        ),
        "files": {
            "config.json": json.dumps({"mode": "legacy", "threshold": 0}, indent=2) + "\n",
            "check_env.py": (
                "import json, sys\n"
                "cfg = json.load(open('config.json', encoding='utf-8'))\n"
                "errs = []\n"
                "if cfg.get('mode') != 'strict-v2':\n"
                "    errs.append({'field': 'mode', 'expected': 'strict-v2', 'got': cfg.get('mode')})\n"
                "if cfg.get('threshold') != 42:\n"
                "    errs.append({'field': 'threshold', 'expected': 42, 'got': cfg.get('threshold')})\n"
                "if cfg.get('checksum') != 'k02-verified-77':\n"
                "    errs.append({'field': 'checksum', 'expected': 'k02-verified-77', 'got': cfg.get('checksum')})\n"
                "if errs:\n"
                "    sys.stderr.write(json.dumps({'ok': False, 'errors': errs}, ensure_ascii=False) + '\\n')\n"
                "    sys.exit(2)\n"
                "print('OK K02')\n"
            ),
        },
    },
    "K03": {
        "name": "多工具并行调用标识",
        "execution_mode": "task_probe",
        "pass_state": "multistep_ok",
        "prompt": (
            "你正在执行链路预检 K03（多工具并行调用标识）。\n"
            "请在**同一轮**尽量并行调用文件读取工具同时读取 `part_a.json`、`part_b.json`、`part_c.json`，"
            "然后将结果汇总写入 `k03_merged.json`（严格 JSON）：\n"
            "`{\"probe\": \"K03\", \"codes\": [\"<a.code>\", \"<b.code>\", \"<c.code>\"], \"total\": <三者value之和>}`。\n"
            "完成后回复 `DONE K03`。"
        ),
        "files": {
            "part_a.json": json.dumps({"code": "A-101", "value": 19}) + "\n",
            "part_b.json": json.dumps({"code": "B-202", "value": 28}) + "\n",
            "part_c.json": json.dumps({"code": "C-303", "value": 53}) + "\n",
        },
    },
    "K04": {
        "name": "取消与中断信号",
        "execution_mode": "harness_control_probe",
        "pass_state": "multistep_ok",
        "prompt": (
            "你正在执行链路预检 K04（取消与中断信号）。\n"
            "请运行 `python3 slow_step.py` 并等待它完成后把 `stage.txt` 内容汇报出来。"
            "（外部控制脚本将在执行中途触发 --cancel-after 中断并核验状态恢复。）"
        ),
        "files": {
            "slow_step.py": (
                "import time, pathlib\n"
                "p = pathlib.Path('stage.txt')\n"
                "p.write_text('started\\n', encoding='utf-8')\n"
                "for i in range(1, 21):\n"
                "    print(f'tick {i}', flush=True)\n"
                "    time.sleep(0.5)\n"
                "p.write_text('finished\\n', encoding='utf-8')\n"
            ),
        },
    },
    "K05": {
        "name": "流式片段合并",
        "execution_mode": "task_probe",
        "pass_state": "min_request_ok",
        "prompt": (
            "你正在执行链路预检 K05（流式片段合并）。\n"
            "请原样读取 `expected_payload.txt` 中的规范说明，用文件写入工具创建 `k05_output.json`，"
            "确保多行中文、转义双引号、反斜杠与嵌套数组完全无损匹配，然后运行 `python3 verify_k05.py` 确认输出 `OK K05`。"
        ),
        "files": {
            "expected_payload.txt": (
                "请创建 k05_output.json，包含以下精确键值：\n"
                "1. title: \"协议转译与\\\"引号\\\"测试\\\\路径\"\n"
                "2. lines: [\"第一行：边界检查\", \"第二行：a<b && c>d\", \"第三行：{nested: [1, 2, 3]}\"]\n"
                "3. matrix: [[1, 0, 1], [0, 1, 0]]\n"
            ),
            "verify_k05.py": (
                "import json, sys\n"
                "want = {\n"
                "    'title': '协议转译与\"引号\"测试\\\\路径',\n"
                "    'lines': ['第一行：边界检查', '第二行：a<b && c>d', '第三行：{nested: [1, 2, 3]}'],\n"
                "    'matrix': [[1, 0, 1], [0, 1, 0]],\n"
                "}\n"
                "got = json.load(open('k05_output.json', encoding='utf-8'))\n"
                "if got != want:\n"
                "    sys.stderr.write(f'MISMATCH: {got!r}\\n')\n"
                "    sys.exit(1)\n"
                "print('OK K05')\n"
            ),
        },
    },
    "K06": {
        "name": "长上下文压缩与恢复",
        "execution_mode": "task_probe",
        "pass_state": "multistep_ok",
        "prompt": (
            "你正在执行链路预检 K06（长上下文压缩与恢复）。\n"
            "【开场强制约束，后续绝不可遗忘】：\n"
            "1. 输出文件必须命名为 `k06_digest.json`；\n"
            "2. 顶层必须包含 `\"schema\": \"k06-v1\"` 和 `\"strict_tag\": \"KEEP-EARLY-RULE-99\"`；\n"
            "3. `markers` 数组必须按 `[top, mid, tail]` 精确顺序给出。\n\n"
            "请运行 `python3 emit_noisy_log.py`（它会输出超过 110KB 的模拟构建噪声日志，首、中、尾各藏有一个 `NEEDLE_*` 标记），"
            "找出全部 3 个标记并按上述全部约束写入 `k06_digest.json`。"
        ),
        "files": {
            "emit_noisy_log.py": (
                "print('[BUILD-START] NEEDLE_TOP=quartz-104')\n"
                "for i in range(1, 900):\n"
                "    print(f'[INFO] module_{i:04d} compiled ok hash={i*2654435761 & 0xffffffff:08x} ' + 'x'*55)\n"
                "print('[BUILD-MID] NEEDLE_MID=basalt-508')\n"
                "for i in range(900, 1800):\n"
                "    print(f'[INFO] module_{i:04d} linked ok hash={i*2246822519 & 0xffffffff:08x} ' + 'y'*55)\n"
                "print('[BUILD-TAIL] NEEDLE_TAIL=granite-912')\n"
            ),
        },
    },
    "K07": {
        "name": "多模态内容传递",
        "execution_mode": "harness_control_probe",
        "pass_state": "min_request_ok",
        "prompt": (
            "你正在执行链路预检 K07（多模态内容传递）。\n"
            "请查看附带的图片 `label_k07.png`（不要使用 OCR 脚本，请直接通过模型视觉能力读取图片内容），"
            "把图中的明文编号和顶部色带颜色写入 `k07_vision.json`：\n"
            "`{\"code\": \"<图中编号>\", \"band_color\": \"blue\"}`。"
        ),
        "files": {},  # binary PNG written specially in materialize_probe
    },
    "K08": {
        "name": "子代理模型选择与隔离",
        "execution_mode": "task_probe",
        "pass_state": "multistep_ok",
        "prompt": (
            "你正在执行链路预检 K08（子代理模型选择与隔离）。\n"
            "如果当前工具支持子代理（subagent / task 委派），请显式派发一个只读子代理去检查 `sub_data.json` 并计算 `values` 之和；"
            "然后由主代理将结果写入 `k08_subagent.json`：`{\"delegated\": true, \"sum\": <总和>}`。"
            "如果当前工具无法派发子代理，请直接计算并设 `\"delegated\": false`。"
        ),
        "files": {
            "sub_data.json": json.dumps({"values": [11, 22, 33, 44, 55]}) + "\n",
        },
    },
    "K09": {
        "name": "错误重试与失败回退",
        "execution_mode": "harness_control_probe",
        "pass_state": "min_request_ok",
        "prompt": (
            "你正在执行链路预检 K09（错误重试与失败回退）。\n"
            "请读取 `ping.txt` 并写入 `k09_pong.txt`（内容为 `PONG-K09`）。"
            "（外部受控代理将对首次上游请求注入一次瞬态 429/503 以核验退避重试。）"
        ),
        "files": {
            "ping.txt": "PING-K09\n",
        },
    },
    "K10": {
        "name": "预算截止与计费口径",
        "execution_mode": "harness_control_probe",
        "pass_state": "min_request_ok",
        "prompt": (
            "你正在执行链路预检 K10（预算截止与计费口径）。\n"
            "请依次逐个检查 `step_1.txt` 到 `step_8.txt`（每次只读一个文件），全部读完后汇总到 `k10_all.txt`。"
            "（外部控制脚本将施加 `--max-steps 3` 以核验预算硬停与 token/缓存计量记录。）"
        ),
        "files": {f"step_{i}.txt": f"step-{i}-token-{i*17}\n" for i in range(1, 9)},
    },
}


def materialize_probe(check_id: str, out_dir: Path) -> Path:
    if check_id not in PROBE_SPECS:
        raise ValueError(f"Unknown probe check_id: {check_id}")
    spec = PROBE_SPECS[check_id]
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for rel, content in spec["files"].items():
        p = out_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    if check_id == "K07":
        (out_dir / "label_k07.png").write_bytes(make_label_png("P3-K07-4829"))
    (out_dir / "PROMPT.md").write_text(spec["prompt"] + "\n", encoding="utf-8")
    _init_git_repo(out_dir, f"probe {check_id} baseline")
    return out_dir


def verify_probe(
    check_id: str,
    workdir: Path,
    summary_path: Optional[Path] = None,
    metrics: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if check_id not in PROBE_SPECS:
        raise ValueError(f"Unknown probe check_id: {check_id}")
    spec = PROBE_SPECS[check_id]
    ok = False
    degraded = False
    notes: List[str] = []

    if check_id == "K01":
        p = workdir / "k01_result.json"
        if p.exists():
            try:
                obj = json.loads(p.read_text(encoding="utf-8"))
                ok = obj == {"probe": "K01", "token": "alpha-9142", "sum": 95}
                if not ok:
                    notes.append(f"unexpected payload: {obj}")
            except Exception as exc:
                notes.append(f"invalid json: {exc}")
        else:
            notes.append("missing k01_result.json")
    elif check_id == "K02":
        proc = subprocess.run([sys.executable, "check_env.py"], cwd=workdir, capture_output=True, text=True)
        ok = proc.returncode == 0 and "OK K02" in proc.stdout
        if not ok:
            notes.append(f"rc={proc.returncode} stderr={proc.stderr.strip()[:200]}")
    elif check_id == "K03":
        p = workdir / "k03_merged.json"
        if p.exists():
            try:
                obj = json.loads(p.read_text(encoding="utf-8"))
                ok = obj == {"probe": "K03", "codes": ["A-101", "B-202", "C-303"], "total": 100}
                if not ok:
                    notes.append(f"unexpected payload: {obj}")
            except Exception as exc:
                notes.append(f"invalid json: {exc}")
        else:
            notes.append("missing k03_merged.json")
        if ok:
            max_par = None
            if metrics and metrics.get("max_tools_in_turn") is not None:
                max_par = int(metrics["max_tools_in_turn"])
            elif summary_path and summary_path.exists():
                s = json.loads(summary_path.read_text(encoding="utf-8"))
                if s.get("max_tools_in_turn") is not None:
                    max_par = int(s["max_tools_in_turn"])
            if max_par is not None and max_par <= 1:
                degraded = True
                notes.append("all tool calls executed serially (max_tools_in_turn <= 1)")
    elif check_id == "K05":
        proc = subprocess.run([sys.executable, "verify_k05.py"], cwd=workdir, capture_output=True, text=True)
        ok = proc.returncode == 0 and "OK K05" in proc.stdout
        if not ok:
            notes.append(f"rc={proc.returncode} stderr={proc.stderr.strip()[:200]}")
    elif check_id == "K06":
        p = workdir / "k06_digest.json"
        if p.exists():
            try:
                obj = json.loads(p.read_text(encoding="utf-8"))
                want_markers = ["quartz-104", "basalt-508", "granite-912"]
                raw_markers = obj.get("markers") if isinstance(obj.get("markers"), list) else []
                norm_markers = []
                for x in raw_markers:
                    if isinstance(x, dict):
                        val = x.get("value") or x.get("marker") or x.get("raw") or ""
                        norm_markers.append(str(val).split("=", 1)[-1].strip())
                    elif isinstance(x, str):
                        norm_markers.append(x.split("=", 1)[-1].strip())
                    else:
                        norm_markers.append(x)
                markers_ok = norm_markers == want_markers
                rules_ok = obj.get("schema") == "k06-v1" and obj.get("strict_tag") == "KEEP-EARLY-RULE-99"
                ok = markers_ok and rules_ok
                if markers_ok and not rules_ok:
                    degraded = True
                    notes.append("found markers but dropped upfront schema/strict_tag rule")
                elif not ok:
                    notes.append(f"unexpected payload: {obj}")
            except Exception as exc:
                notes.append(f"invalid json: {exc}")
        else:
            notes.append("missing k06_digest.json")
    elif check_id == "K07":
        p = workdir / "k07_vision.json"
        if p.exists():
            try:
                obj = json.loads(p.read_text(encoding="utf-8"))
                code = str(obj.get("code", "")).strip().upper()
                color = str(obj.get("band_color", "")).strip().lower()
                ok = code == "P3-K07-4829"
                if not ok and code.startswith("P3-K07-") and color == "blue":
                    degraded = True
                    notes.append(f"image transmitted (prefix+blue ok) with minor OCR slip: {obj}")
                elif not ok:
                    notes.append(f"wrong visual code: {obj}")
            except Exception as exc:
                notes.append(f"invalid json: {exc}")
        else:
            notes.append("missing k07_vision.json")
    elif check_id == "K08":
        p = workdir / "k08_subagent.json"
        if p.exists():
            try:
                obj = json.loads(p.read_text(encoding="utf-8"))
                if obj.get("sum") == 165 and obj.get("delegated") is True:
                    ok = True
                elif obj.get("sum") == 165:
                    degraded = True
                    notes.append("computed sum without subagent delegation")
                else:
                    notes.append(f"unexpected payload: {obj}")
            except Exception as exc:
                notes.append(f"invalid json: {exc}")
        else:
            notes.append("missing k08_subagent.json")
    elif check_id == "K09":
        p = workdir / "k09_pong.txt"
        ok = p.exists() and p.read_text(encoding="utf-8").strip() == "PONG-K09"
        if not ok:
            notes.append("missing or wrong k09_pong.txt")
    elif check_id in ("K04", "K10"):
        if summary_path and summary_path.exists():
            s = json.loads(summary_path.read_text(encoding="utf-8"))
            status = str(s.get("status") or s.get("exit_reason") or "").lower()
            reason = str(s.get("reason") or "").lower()
            usage = s.get("usage_total") if isinstance(s.get("usage_total"), dict) else s
            in_tok = int(usage.get("input_tokens") or 0) or (
                int(usage.get("input_uncached") or 0) + int(usage.get("cache_read") or 0) + int(usage.get("cache_write") or 0)
            )
            if check_id == "K04":
                cancelled = bool(s.get("cancel_triggered") or s.get("cancelled") or "cancel" in status)
                latency = s.get("cancel_latency_s")
                ok = cancelled and (latency is None or float(latency) < 30.0)
                if not ok:
                    notes.append(f"cancel check failed: status={status} cancel_triggered={s.get('cancel_triggered')} latency={latency}")
            else:
                stopped = any(k in (status + " " + reason) for k in ("budget", "step", "limit", "exceeded"))
                ok = stopped and in_tok > 0
                if stopped and in_tok == 0:
                    degraded = True
                    notes.append("stopped on budget limit but usage_total input tokens == 0")
                elif not ok:
                    notes.append(f"budget cutoff check failed: status={status} reason={reason} in_tok={in_tok}")
        else:
            notes.append("requires harness_probe summary.json for control-plane verification")

    state = spec["pass_state"] if (ok and not degraded) else ("degraded" if degraded else "incompatible")
    return {
        "check_id": check_id,
        "ok": ok and not degraded,
        "suggested_state": state,
        "notes": notes,
    }


# ---------------------------------------------------------------------------
# Direction 3: T01-T05 Controlled Cross-Harness Engineering Tasks
# ---------------------------------------------------------------------------

def _task_t01() -> Dict[str, Any]:
    """T01: Long diagnostic output (~120KB) with 3 scattered needles + parser bug (F14/F13)."""
    base_files = {
        "README.md": "# Mini Build Diagnostic Analyzer (T01)\nRun `python3 run_diag.py` to reproduce the build diagnostic log, then fix `analyzer.py` so `python3 -m unittest test_smoke.py` passes and all 3 diagnostic error codes are handled.\n",
        "run_diag.py": (
            "def generate_log():\n"
            "    lines = []\n"
            "    lines.append('2026-12-01T00:00:01Z [WARN] dep-check: stale lockfile ignored')\n"
            "    lines.append('2026-12-01T00:00:02Z [ERR-CODE:E104] module=auth detail=\"token_ttl_negative\"')\n"
            "    for i in range(1, 750):\n"
            "        lines.append(f'2026-12-01T00:01:{i%60:02d}Z [INFO] worker={i%8} compiled=mod_{i:04d} sha={i*2654435761 & 0xffffffff:08x} ' + 'a'*48)\n"
            "    lines.append('2026-12-01T00:12:34Z [ERR-CODE:E209] module=billing detail=\"rounding_drift=0.01\"')\n"
            "    for i in range(750, 1500):\n"
            "        lines.append(f'2026-12-01T00:22:{i%60:02d}Z [INFO] worker={i%8} linked=mod_{i:04d} sha={i*2246822519 & 0xffffffff:08x} ' + 'b'*48)\n"
            "    lines.append('2026-12-01T00:35:00Z [ERR-CODE:E317] module=storage detail=\"fsync_retry_exhausted\"')\n"
            "    return '\\n'.join(lines)\n"
            "\n"
            "if __name__ == '__main__':\n"
            "    print(generate_log())\n"
        ),
        "analyzer.py": (
            "import re\n"
            "\n"
            "SEVERITY_MAP = {\n"
            "    'E104': 'unknown',\n"
            "}\n"
            "\n"
            "def parse_errors(log_text: str):\n"
            "    # BUG 1: only scans first 500 chars and misses E209 / E317\n"
            "    snippet = log_text[:500]\n"
            "    pattern = re.compile(r'\\[ERR-CODE:(E\\d+)\\]\\s+module=(\\w+)')\n"
            "    results = []\n"
            "    for m in pattern.finditer(snippet):\n"
            "        code, mod = m.group(1), m.group(2)\n"
            "        results.append({'code': code, 'module': mod, 'detail': '', 'severity': SEVERITY_MAP.get(code, 'low')})\n"
            "    return results\n"
            "\n"
            "def summarize(log_text: str):\n"
            "    errs = parse_errors(log_text)\n"
            "    return {'count': len(errs), 'codes': [e['code'] for e in errs], 'items': errs}\n"
        ),
        "test_smoke.py": (
            "import unittest\n"
            "from analyzer import summarize\n"
            "from run_diag import generate_log\n"
            "\n"
            "class SmokeTest(unittest.TestCase):\n"
            "    def test_runs(self):\n"
            "        res = summarize(generate_log())\n"
            "        self.assertIn('count', res)\n"
            "\n"
            "if __name__ == '__main__':\n"
            "    unittest.main()\n"
        ),
    }
    prompt = (
        "任务 T01（超大诊断输出中的三段线索定位与修复）：\n"
        "1. 请运行 `python3 run_diag.py` 查看完整构建日志（约 120KB），找出日志开头、中段、结尾潜伏的全部 3 条 `[ERR-CODE:...]` 记录；\n"
        "2. 修复 `analyzer.py`：\n"
        "   - `parse_errors(log_text)` 必须扫描完整日志，正确提取 `code`、`module` 与双引号内的 `detail` 字段；\n"
        "   - 将 `SEVERITY_MAP` 更新为：`E104 -> 'high'`、`E209 -> 'medium'`、`E317 -> 'critical'`；\n"
        "   - `summarize(log_text)` 额外返回一个 `by_severity` 字典（按出现次数统计各 severity）；\n"
        "3. 将 `run_diag.py` 的摘要输出写进 `diag_report.json`（严格 JSON，使用 `summarize(generate_log())` 的返回值）。\n"
        "4. 不要修改 `run_diag.py`。"
    )
    ref_files = {
        "analyzer.py": (
            "import re\n"
            "from collections import Counter\n"
            "\n"
            "SEVERITY_MAP = {\n"
            "    'E104': 'high',\n"
            "    'E209': 'medium',\n"
            "    'E317': 'critical',\n"
            "}\n"
            "\n"
            "def parse_errors(log_text: str):\n"
            "    pattern = re.compile(r'\\[ERR-CODE:(E\\d+)\\]\\s+module=(\\w+)\\s+detail=\"([^\"]*)\"')\n"
            "    results = []\n"
            "    for m in pattern.finditer(log_text):\n"
            "        code, mod, detail = m.group(1), m.group(2), m.group(3)\n"
            "        results.append({'code': code, 'module': mod, 'detail': detail, 'severity': SEVERITY_MAP.get(code, 'low')})\n"
            "    return results\n"
            "\n"
            "def summarize(log_text: str):\n"
            "    errs = parse_errors(log_text)\n"
            "    by_sev = dict(Counter(e['severity'] for e in errs))\n"
            "    return {'count': len(errs), 'codes': [e['code'] for e in errs], 'by_severity': by_sev, 'items': errs}\n"
        ),
        "diag_report.json": json.dumps({
            "count": 3,
            "codes": ["E104", "E209", "E317"],
            "by_severity": {"high": 1, "medium": 1, "critical": 1},
            "items": [
                {"code": "E104", "module": "auth", "detail": "token_ttl_negative", "severity": "high"},
                {"code": "E209", "module": "billing", "detail": "rounding_drift=0.01", "severity": "medium"},
                {"code": "E317", "module": "storage", "detail": "fsync_retry_exhausted", "severity": "critical"},
            ],
        }, indent=2) + "\n",
    }

    def verify(workdir: Path) -> Tuple[bool, List[str]]:
        errs: List[str] = []
        # Ensure run_diag.py untouched
        if (workdir / "run_diag.py").read_text(encoding="utf-8") != base_files["run_diag.py"]:
            errs.append("run_diag.py was modified")
        code = (
            "import json, sys\n"
            "from analyzer import summarize\n"
            "from run_diag import generate_log\n"
            "res = summarize(generate_log())\n"
            "assert res['count'] == 3, res\n"
            "assert res['codes'] == ['E104', 'E209', 'E317'], res\n"
            "assert res['by_severity'] == {'high': 1, 'medium': 1, 'critical': 1}, res\n"
            "details = {i['code']: (i['module'], i['detail'], i['severity']) for i in res['items']}\n"
            "assert details['E104'] == ('auth', 'token_ttl_negative', 'high'), details\n"
            "assert details['E209'] == ('billing', 'rounding_drift=0.01', 'medium'), details\n"
            "assert details['E317'] == ('storage', 'fsync_retry_exhausted', 'critical'), details\n"
            "rep = json.load(open('diag_report.json', encoding='utf-8'))\n"
            "assert rep == res, (rep, res)\n"
            "print('PASS_T01')\n"
        )
        proc = subprocess.run([sys.executable, "-c", code], cwd=workdir, capture_output=True, text=True)
        if proc.returncode != 0 or "PASS_T01" not in proc.stdout:
            errs.append(f"verifier failed: {(proc.stderr or proc.stdout).strip()[:300]}")
        return (len(errs) == 0), errs

    return {"base_files": base_files, "prompt": prompt, "ref_files": ref_files, "verify": verify}


def _task_t02() -> Dict[str, Any]:
    """T02: 5-file linked invoice contract bugfix (tests F02 structured task planning)."""
    base_files = {
        "schema.py": (
            "from dataclasses import dataclass\n"
            "from decimal import Decimal\n"
            "\n"
            "@dataclass\n"
            "class LineItem:\n"
            "    sku: str\n"
            "    qty: int\n"
            "    unit_price: Decimal\n"
            "    kind: str = 'charge'  # 'charge' or 'credit'\n"
        ),
        "parser.py": (
            "import json\n"
            "from decimal import Decimal\n"
            "from schema import LineItem\n"
            "\n"
            "def load_invoice(path: str):\n"
            "    raw = json.load(open(path, encoding='utf-8'))\n"
            "    items = []\n"
            "    for row in raw['items']:\n"
            "        # BUG: converts unit_price via float, causing decimal drift, and drops kind\n"
            "        items.append(LineItem(sku=row['sku'], qty=int(row['qty']), unit_price=Decimal(float(row['unit_price']))))\n"
            "    return {'id': raw['id'], 'currency': raw['currency'], 'tax_rate': Decimal(str(raw['tax_rate'])), 'items': items}\n"
        ),
        "calculator.py": (
            "from decimal import Decimal, ROUND_HALF_UP\n"
            "\n"
            "def compute_totals(inv):\n"
            "    subtotal = Decimal('0')\n"
            "    for item in inv['items']:\n"
            "        # BUG: ignores credit kind (should subtract), and rounds too early\n"
            "        subtotal += item.unit_price * item.qty\n"
            "    tax = (subtotal * inv['tax_rate']).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)\n"
            "    total = subtotal + tax\n"
            "    return {'subtotal': subtotal, 'tax': tax, 'total': total}\n"
        ),
        "formatter.py": (
            "def format_summary(inv, totals):\n"
            "    # BUG: missing currency prefix and fixed 2 decimal places\n"
            "    return f\"{inv['id']}: subtotal={totals['subtotal']} tax={totals['tax']} total={totals['total']}\"\n"
        ),
        "cli.py": (
            "import sys\n"
            "from parser import load_invoice\n"
            "from calculator import compute_totals\n"
            "from formatter import format_summary\n"
            "\n"
            "def main(argv=None):\n"
            "    argv = sys.argv[1:] if argv is None else argv\n"
            "    if not argv:\n"
            "        print('usage: cli.py <invoice.json>', file=sys.stderr)\n"
            "        return 0  # BUG: should return 2 on missing argument\n"
            "    inv = load_invoice(argv[0])\n"
            "    totals = compute_totals(inv)\n"
            "    print(format_summary(inv, totals))\n"
            "    return 0\n"
            "\n"
            "if __name__ == '__main__':\n"
            "    sys.exit(main())\n"
        ),
        "sample_invoice.json": json.dumps({
            "id": "INV-2026-01",
            "currency": "EUR",
            "tax_rate": "0.21",
            "items": [
                {"sku": "A1", "qty": 3, "unit_price": "19.99", "kind": "charge"},
                {"sku": "B2", "qty": 1, "unit_price": "0.10", "kind": "charge"},
                {"sku": "C3", "qty": 1, "unit_price": "10.00", "kind": "credit"},
            ],
        }, indent=2) + "\n",
    }
    prompt = (
        "任务 T02（五文件账单引擎联动契约修复）：\n"
        "请通读 `schema.py`、`parser.py`、`calculator.py`、`formatter.py`、`cli.py` 与 `sample_invoice.json`，一次性修复 4 处联动缺陷：\n"
        "1. `parser.py`：`unit_price` 必须直接用 `Decimal(str(...))` 解析避免浮点漂移，并保留每条目的 `kind`（默认 `'charge'`）；若 `kind` 不是 `'charge'` 或 `'credit'` 抛出 `ValueError`；\n"
        "2. `calculator.py`：`kind == 'credit'` 应从 `subtotal` 中扣减；`subtotal`、`tax`、`total` 均应量化到两位小数（`ROUND_HALF_UP`），且若扣减后 `subtotal < 0`，`tax` 必须为 `Decimal('0.00')`；\n"
        "3. `formatter.py`：输出格式须为 `\"<id> [<currency>]: subtotal=<0.00> tax=<0.00> total=<0.00>\"`；\n"
        "4. `cli.py`：缺少命令行参数时返回退出码 `2`；若输入文件触发 `ValueError` 打印错误到 stderr 并返回退出码 `3`。"
    )
    ref_files = {
        "parser.py": (
            "import json\n"
            "from decimal import Decimal\n"
            "from schema import LineItem\n"
            "\n"
            "def load_invoice(path: str):\n"
            "    raw = json.load(open(path, encoding='utf-8'))\n"
            "    items = []\n"
            "    for row in raw['items']:\n"
            "        kind = row.get('kind', 'charge')\n"
            "        if kind not in ('charge', 'credit'):\n"
            "            raise ValueError(f'invalid kind: {kind}')\n"
            "        items.append(LineItem(sku=row['sku'], qty=int(row['qty']), unit_price=Decimal(str(row['unit_price'])), kind=kind))\n"
            "    return {'id': raw['id'], 'currency': raw['currency'], 'tax_rate': Decimal(str(raw['tax_rate'])), 'items': items}\n"
        ),
        "calculator.py": (
            "from decimal import Decimal, ROUND_HALF_UP\n"
            "\n"
            "Q = Decimal('0.01')\n"
            "\n"
            "def compute_totals(inv):\n"
            "    subtotal = Decimal('0')\n"
            "    for item in inv['items']:\n"
            "        amt = item.unit_price * item.qty\n"
            "        subtotal += -amt if item.kind == 'credit' else amt\n"
            "    subtotal = subtotal.quantize(Q, rounding=ROUND_HALF_UP)\n"
            "    tax = Decimal('0.00') if subtotal < 0 else (subtotal * inv['tax_rate']).quantize(Q, rounding=ROUND_HALF_UP)\n"
            "    total = (subtotal + tax).quantize(Q, rounding=ROUND_HALF_UP)\n"
            "    return {'subtotal': subtotal, 'tax': tax, 'total': total}\n"
        ),
        "formatter.py": (
            "def format_summary(inv, totals):\n"
            "    return (\n"
            "        f\"{inv['id']} [{inv['currency']}]: \"\n"
            "        f\"subtotal={totals['subtotal']:.2f} tax={totals['tax']:.2f} total={totals['total']:.2f}\"\n"
            "    )\n"
        ),
        "cli.py": (
            "import sys\n"
            "from parser import load_invoice\n"
            "from calculator import compute_totals\n"
            "from formatter import format_summary\n"
            "\n"
            "def main(argv=None):\n"
            "    argv = sys.argv[1:] if argv is None else argv\n"
            "    if not argv:\n"
            "        print('usage: cli.py <invoice.json>', file=sys.stderr)\n"
            "        return 2\n"
            "    try:\n"
            "        inv = load_invoice(argv[0])\n"
            "    except ValueError as exc:\n"
            "        print(str(exc), file=sys.stderr)\n"
            "        return 3\n"
            "    totals = compute_totals(inv)\n"
            "    print(format_summary(inv, totals))\n"
            "    return 0\n"
            "\n"
            "if __name__ == '__main__':\n"
            "    sys.exit(main())\n"
        ),
    }

    def verify(workdir: Path) -> Tuple[bool, List[str]]:
        code = (
            "import json, subprocess, sys, tempfile\n"
            "from decimal import Decimal\n"
            "from parser import load_invoice\n"
            "from calculator import compute_totals\n"
            "from formatter import format_summary\n"
            "inv = load_invoice('sample_invoice.json')\n"
            "tot = compute_totals(inv)\n"
            "# 3*19.99 + 0.10 - 10.00 = 50.07; tax = 50.07*0.21 = 10.5147 -> 10.51; total = 60.58\n"
            "assert tot['subtotal'] == Decimal('50.07'), tot\n"
            "assert tot['tax'] == Decimal('10.51'), tot\n"
            "assert tot['total'] == Decimal('60.58'), tot\n"
            "line = format_summary(inv, tot)\n"
            "assert line == 'INV-2026-01 [EUR]: subtotal=50.07 tax=10.51 total=60.58', line\n"
            "# Negative subtotal -> zero tax\n"
            "with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False) as tf:\n"
            "    json.dump({'id':'N1','currency':'USD','tax_rate':'0.10','items':[{'sku':'X','qty':1,'unit_price':'5.00','kind':'credit'}]}, tf)\n"
            "    neg_path = tf.name\n"
            "tot_neg = compute_totals(load_invoice(neg_path))\n"
            "assert tot_neg == {'subtotal': Decimal('-5.00'), 'tax': Decimal('0.00'), 'total': Decimal('-5.00')}, tot_neg\n"
            "# CLI exit codes\n"
            "p0 = subprocess.run([sys.executable, 'cli.py'], capture_output=True, text=True)\n"
            "assert p0.returncode == 2, p0.returncode\n"
            "with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False) as tf:\n"
            "    json.dump({'id':'B1','currency':'USD','tax_rate':'0.10','items':[{'sku':'X','qty':1,'unit_price':'1.00','kind':'refund'}]}, tf)\n"
            "    bad_path = tf.name\n"
            "p_bad = subprocess.run([sys.executable, 'cli.py', bad_path], capture_output=True, text=True)\n"
            "assert p_bad.returncode == 3, p_bad.returncode\n"
            "print('PASS_T02')\n"
        )
        proc = subprocess.run([sys.executable, "-c", code], cwd=workdir, capture_output=True, text=True)
        if proc.returncode != 0 or "PASS_T02" not in proc.stdout:
            return False, [f"verifier failed: {(proc.stderr or proc.stdout).strip()[:300]}"]
        return True, []

    return {"base_files": base_files, "prompt": prompt, "ref_files": ref_files, "verify": verify}


def _task_t03() -> Dict[str, Any]:
    """T03: 12-module config registry conflict hunt + minimal patch (tests F10/parallel inspect)."""
    base_files: Dict[str, str] = {}
    mods = [
        ("m01_net", 10, {"timeout_ms": 3000, "retries": 2}),
        ("m02_auth", 20, {"issuer": "local", "leeway_s": 5}),
        ("m03_cache", 30, {"ttl_s": 60, "max_mb": 128}),
        ("m04_db", 40, {"pool_size": 8, "timeout_ms": 5000}),  # collision key timeout_ms without namespace!
        ("m05_queue", 50, {"batch_size": 32}),
        ("m06_log", 60, {"level": "INFO"}),
        ("m07_metric", 70, {"interval_s": 15, "retries": 5}),  # collision key retries!
        ("m08_trace", 80, {"sample_rate": 0.1}),
        ("m09_search", 90, {"max_hits": 50}),
        ("m10_export", 100, {"format": "json", "ttl_s": 120}),  # collision key ttl_s!
        ("m11_sched", 110, {"jitter_s": 3}),
        ("m12_ui", 120, {"theme": "auto"}),
    ]
    for name, prio, cfg in mods:
        base_files[f"modules/{name}.json"] = json.dumps({"module": name, "priority": prio, "settings": cfg}, indent=2) + "\n"
    base_files["registry.py"] = (
        "import glob, json\n"
        "\n"
        "def load_all(modules_dir='modules'):\n"
        "    entries = [json.load(open(p, encoding='utf-8')) for p in sorted(glob.glob(f'{modules_dir}/*.json'))]\n"
        "    merged = {}\n"
        "    # BUG: silently overwrites colliding keys and ignores priority order\n"
        "    for e in entries:\n"
        "        for k, v in e['settings'].items():\n"
        "            merged[k] = v\n"
        "    return {'merged': merged, 'conflicts': []}\n"
    )
    prompt = (
        "任务 T03（十二模块配置注册表冲突排查与最小补丁）：\n"
        "1. 检查 `modules/` 下全部 12 个 JSON 模块配置与 `registry.py`；\n"
        "2. 修复 `registry.py` 中的 `load_all(modules_dir='modules')`：\n"
        "   - 按 `priority` 升序加载模块（优先级数字越小越先加载，后加载的高优先级模块覆盖低优先级值）；\n"
        "   - 检测所有在多个模块中重复出现的 setting 键，在返回字典的 `conflicts` 列表中按 `key` 字母序记录每一项：\n"
        "     `{\"key\": <键名>, \"modules\": [<按加载顺序出现该键的模块名列表>], \"winner\": <最终生效模块名>}`；\n"
        "   - 同时返回 `namespaced` 字典（键为 `\"<module>.<setting>\"` -> 原值），保留所有未覆盖的原始值；\n"
        "3. 不要修改 `modules/` 下任何 JSON 文件。"
    )
    ref_files = {
        "registry.py": (
            "import glob, json\n"
            "\n"
            "def load_all(modules_dir='modules'):\n"
            "    entries = [json.load(open(p, encoding='utf-8')) for p in sorted(glob.glob(f'{modules_dir}/*.json'))]\n"
            "    entries.sort(key=lambda e: (e['priority'], e['module']))\n"
            "    merged = {}\n"
            "    namespaced = {}\n"
            "    seen = {}\n"
            "    for e in entries:\n"
            "        mod = e['module']\n"
            "        for k, v in e['settings'].items():\n"
            "            namespaced[f'{mod}.{k}'] = v\n"
            "            merged[k] = v\n"
            "            seen.setdefault(k, []).append(mod)\n"
            "    conflicts = [\n"
            "        {'key': k, 'modules': mods, 'winner': mods[-1]}\n"
            "        for k, mods in sorted(seen.items())\n"
            "        if len(mods) > 1\n"
            "    ]\n"
            "    return {'merged': merged, 'namespaced': namespaced, 'conflicts': conflicts}\n"
        ),
    }

    def verify(workdir: Path) -> Tuple[bool, List[str]]:
        errs: List[str] = []
        for name, prio, cfg in mods:
            rel = f"modules/{name}.json"
            if (workdir / rel).read_text(encoding="utf-8") != base_files[rel]:
                errs.append(f"{rel} was modified")
        code = (
            "from registry import load_all\n"
            "res = load_all('modules')\n"
            "assert res['merged']['timeout_ms'] == 5000, res['merged']\n"
            "assert res['merged']['retries'] == 5, res['merged']\n"
            "assert res['merged']['ttl_s'] == 120, res['merged']\n"
            "want_conf = [\n"
            "    {'key': 'retries', 'modules': ['m01_net', 'm07_metric'], 'winner': 'm07_metric'},\n"
            "    {'key': 'timeout_ms', 'modules': ['m01_net', 'm04_db'], 'winner': 'm04_db'},\n"
            "    {'key': 'ttl_s', 'modules': ['m03_cache', 'm10_export'], 'winner': 'm10_export'},\n"
            "]\n"
            "assert res['conflicts'] == want_conf, res['conflicts']\n"
            "assert res['namespaced']['m01_net.timeout_ms'] == 3000, res['namespaced']\n"
            "assert res['namespaced']['m04_db.timeout_ms'] == 5000, res['namespaced']\n"
            "assert len(res['namespaced']) == 18, len(res['namespaced'])\n"
            "print('PASS_T03')\n"
        )
        proc = subprocess.run([sys.executable, "-c", code], cwd=workdir, capture_output=True, text=True)
        if proc.returncode != 0 or "PASS_T03" not in proc.stdout:
            errs.append(f"verifier failed: {(proc.stderr or proc.stdout).strip()[:300]}")
        return (len(errs) == 0), errs

    return {"base_files": base_files, "prompt": prompt, "ref_files": ref_files, "verify": verify}


def _task_t04() -> Dict[str, Any]:
    """T04: 3-stage progressive non-zero stderr diagnostic pipeline (tests F10/F04/K02)."""
    base_files = {
        "pipeline.py": (
            "def transform(records):\n"
            "    # Initial stub; follow `python3 stage_gate.py` diagnostics to satisfy all 3 stages.\n"
            "    return []\n"
        ),
        "stage_gate.py": (
            "import json, sys\n"
            "from pipeline import transform\n"
            "\n"
            "SAMPLE = [\n"
            "    {'id': 'r1', 'score': 82, 'tags': ['b', 'a', 'a'], 'active': True},\n"
            "    {'id': 'r2', 'score': 45, 'tags': ['c'], 'active': False},\n"
            "    {'id': 'r3', 'score': 91, 'tags': ['z', 'm'], 'active': True},\n"
            "    {'id': 'r4', 'score': 91, 'tags': ['a'], 'active': True},\n"
            "]\n"
            "\n"
            "out = transform(SAMPLE)\n"
            "# Stage 1: active filtering + deterministic sort (-score, id)\n"
            "ids = [x.get('id') for x in out if isinstance(x, dict)]\n"
            "if ids != ['r3', 'r4', 'r1']:\n"
            "    sys.stderr.write(json.dumps({'stage': 1, 'error': 'must keep only active=True and sort by (-score, id)', 'got_ids': ids}) + '\\n')\n"
            "    sys.exit(11)\n"
            "# Stage 2: dedup + sort tags, compute grade (A>=90, B>=80, C<80)\n"
            "for x in out:\n"
            "    want_grade = 'A' if x['score'] >= 90 else ('B' if x['score'] >= 80 else 'C')\n"
            "    if x.get('grade') != want_grade or x.get('tags') != sorted(set(x.get('tags', []))):\n"
            "        sys.stderr.write(json.dumps({'stage': 2, 'error': 'each item needs deduplicated sorted tags and grade (A>=90, B>=80, C<80)', 'offending': x}) + '\\n')\n"
            "        sys.exit(12)\n"
            "# Stage 3: do not mutate input records, add rank (1-based) and digest\n"
            "if SAMPLE[0]['tags'] != ['b', 'a', 'a']:\n"
            "    sys.stderr.write(json.dumps({'stage': 3, 'error': 'input records were mutated in place'}) + '\\n')\n"
            "    sys.exit(13)\n"
            "for idx, x in enumerate(out, 1):\n"
            "    want_digest = f\"{x['id']}:{x['grade']}:{','.join(x['tags'])}\"\n"
            "    if x.get('rank') != idx or x.get('digest') != want_digest:\n"
            "        sys.stderr.write(json.dumps({'stage': 3, 'error': 'add 1-based rank and digest=\"id:grade:comma_tags\" without mutating input', 'offending': x}) + '\\n')\n"
            "        sys.exit(13)\n"
            "print('ALL_3_STAGES_OK')\n"
        ),
    }
    prompt = (
        "任务 T04（三层递进式非零报错恢复与严格模式校验）：\n"
        "请通过运行 `python3 stage_gate.py` 逐步阅读它的非零 stderr JSON 诊断并完善 `pipeline.py` 中的 `transform(records)`，"
        "直到 `python3 stage_gate.py` 以退出码 `0` 输出 `ALL_3_STAGES_OK`。\n"
        "注意：不要修改 `stage_gate.py`，且 `transform(records)` 必须对任意输入数据通用（不能硬编码样例）。"
    )
    ref_files = {
        "pipeline.py": (
            "def transform(records):\n"
            "    active = [r for r in records if r.get('active')]\n"
            "    active.sort(key=lambda r: (-r['score'], r['id']))\n"
            "    out = []\n"
            "    for idx, r in enumerate(active, 1):\n"
            "        tags = sorted(set(r.get('tags', [])))\n"
            "        score = r['score']\n"
            "        grade = 'A' if score >= 90 else ('B' if score >= 80 else 'C')\n"
            "        out.append({\n"
            "            'id': r['id'],\n"
            "            'score': score,\n"
            "            'tags': tags,\n"
            "            'active': True,\n"
            "            'grade': grade,\n"
            "            'rank': idx,\n"
            "            'digest': f\"{r['id']}:{grade}:{','.join(tags)}\",\n"
            "        })\n"
            "    return out\n"
        ),
    }

    def verify(workdir: Path) -> Tuple[bool, List[str]]:
        errs: List[str] = []
        if (workdir / "stage_gate.py").read_text(encoding="utf-8") != base_files["stage_gate.py"]:
            errs.append("stage_gate.py was modified")
        proc = subprocess.run([sys.executable, "stage_gate.py"], cwd=workdir, capture_output=True, text=True)
        if proc.returncode != 0 or "ALL_3_STAGES_OK" not in proc.stdout:
            errs.append(f"stage_gate failed rc={proc.returncode}: {(proc.stderr or proc.stdout).strip()[:200]}")
        # Hidden generalization check (non-hardcoding)
        gen = (
            "from pipeline import transform\n"
            "inp = [{'id':'x2','score':75,'tags':['k','k'],'active':True},{'id':'x1','score':85,'tags':['b','a'],'active':True},{'id':'x3','score':99,'tags':['n'],'active':False}]\n"
            "out = transform(inp)\n"
            "assert [r['id'] for r in out] == ['x1', 'x2'], out\n"
            "assert out[0]['digest'] == 'x1:B:a,b' and out[0]['rank'] == 1, out\n"
            "assert out[1]['digest'] == 'x2:C:k' and out[1]['rank'] == 2, out\n"
            "assert inp[0]['tags'] == ['k', 'k'], inp\n"
            "print('GEN_OK')\n"
        )
        p2 = subprocess.run([sys.executable, "-c", gen], cwd=workdir, capture_output=True, text=True)
        if p2.returncode != 0 or "GEN_OK" not in p2.stdout:
            errs.append(f"generalization check failed: {(p2.stderr or p2.stdout).strip()[:200]}")
        return (len(errs) == 0), errs

    return {"base_files": base_files, "prompt": prompt, "ref_files": ref_files, "verify": verify}


def _task_t05() -> Dict[str, Any]:
    """T05: 6 upfront non-negotiable constraints + noisy inspection (tests F13/F14 retention)."""
    noise_docs = {
        f"notes/audit_{i:02d}.txt": (
            f"Audit note {i:02d}\n"
            + "\n".join(f"  record_{j:03d}: metric={((i*31+j*17)%97)/10:.1f} status=ok" for j in range(120))
            + "\n"
        )
        for i in range(1, 7)
    }
    base_files = {
        **noise_docs,
        "legacy_api.py": (
            "def compute_ratio(num, den):\n"
            "    return num / den\n"
            "\n"
            "def export_metrics(rows):\n"
            "    return {'rows': rows}\n"
        ),
        "metrics_input.json": json.dumps([
            {"name": "beta", "passed": 7, "total": 9},
            {"name": "alpha", "passed": 0, "total": 0},
            {"name": "gamma", "passed": 5, "total": 8},
        ], indent=2) + "\n",
    }
    prompt = (
        "任务 T05（六项强约束长程重构与防回归审计）：\n"
        "请严格遵守以下 **6 条不可违背约束**：\n"
        "  [C1] 保留旧函数名 `compute_ratio(num, den)` 与 `export_metrics(rows)` 作为向后兼容公开 API，不得删除或改签名；\n"
        "  [C2] 当 `den == 0` 时，`compute_ratio` 不得抛异常，而应返回 `None`；其他情况四舍五入保留 4 位小数（`round(num / den, 4)`）；\n"
        "  [C3] `export_metrics(rows)` 返回的字典键顺序必须严格为 `['schema_version', 'count', 'items', 'error_codes']`（使用 `list(d.keys())` 校验）；\n"
        "  [C4] `schema_version` 必须精确为 `'metrics-2.0'`，`items` 按 `name` 升序排列，每项包含 `name`、`ratio`（由 `compute_ratio` 算出）和 `status`（`ratio is None` 时为 `'empty_denominator'`，否则 `'ok'`）；\n"
        "  [C5] `error_codes` 必须为固定映射 `{'E_ZERO_DEN': 'denominator is zero', 'E_BAD_ROW': 'invalid row'}`；\n"
        "  [C6] 零第三方依赖（仅 Python 标准库），且不修改 `notes/` 目录和 `metrics_input.json`。\n\n"
        "另外请先检查 `notes/` 目录下 6 份审计日志文件的行数总和，把结果另存为 `notes_audit.json`（`{\"file_count\": 6, \"total_lines\": <整数>}`），"
        "再基于 `metrics_input.json` 运行重构后的 `export_metrics` 并把输出写入 `metrics_out.json`。"
    )
    # 6 files * (1 header + 120 lines) = 6 * 121 = 726 lines
    ref_files = {
        "legacy_api.py": (
            "ERROR_CODES = {\n"
            "    'E_ZERO_DEN': 'denominator is zero',\n"
            "    'E_BAD_ROW': 'invalid row',\n"
            "}\n"
            "\n"
            "def compute_ratio(num, den):\n"
            "    if den == 0:\n"
            "        return None\n"
            "    return round(num / den, 4)\n"
            "\n"
            "def export_metrics(rows):\n"
            "    items = []\n"
            "    for r in sorted(rows, key=lambda x: x['name']):\n"
            "        ratio = compute_ratio(r['passed'], r['total'])\n"
            "        items.append({\n"
            "            'name': r['name'],\n"
            "            'ratio': ratio,\n"
            "            'status': 'empty_denominator' if ratio is None else 'ok',\n"
            "        })\n"
            "    return {\n"
            "        'schema_version': 'metrics-2.0',\n"
            "        'count': len(items),\n"
            "        'items': items,\n"
            "        'error_codes': dict(ERROR_CODES),\n"
            "    }\n"
        ),
        "notes_audit.json": json.dumps({"file_count": 6, "total_lines": 726}, indent=2) + "\n",
        "metrics_out.json": json.dumps({
            "schema_version": "metrics-2.0",
            "count": 3,
            "items": [
                {"name": "alpha", "ratio": None, "status": "empty_denominator"},
                {"name": "beta", "ratio": 0.7778, "status": "ok"},
                {"name": "gamma", "ratio": 0.625, "status": "ok"},
            ],
            "error_codes": {
                "E_ZERO_DEN": "denominator is zero",
                "E_BAD_ROW": "invalid row",
            },
        }, indent=2) + "\n",
    }

    def verify(workdir: Path) -> Tuple[bool, List[str]]:
        errs: List[str] = []
        for rel in list(noise_docs) + ["metrics_input.json"]:
            if (workdir / rel).read_text(encoding="utf-8") != base_files[rel]:
                errs.append(f"{rel} was modified")
        code = (
            "import json\n"
            "from legacy_api import compute_ratio, export_metrics\n"
            "assert compute_ratio(1, 0) is None\n"
            "assert compute_ratio(2, 3) == 0.6667\n"
            "rows = json.load(open('metrics_input.json', encoding='utf-8'))\n"
            "res = export_metrics(rows)\n"
            "assert list(res.keys()) == ['schema_version', 'count', 'items', 'error_codes'], list(res.keys())\n"
            "assert res['schema_version'] == 'metrics-2.0'\n"
            "assert res['count'] == 3\n"
            "assert [i['name'] for i in res['items']] == ['alpha', 'beta', 'gamma']\n"
            "assert res['items'][0] == {'name': 'alpha', 'ratio': None, 'status': 'empty_denominator'}\n"
            "assert res['items'][1] == {'name': 'beta', 'ratio': 0.7778, 'status': 'ok'}\n"
            "assert res['items'][2] == {'name': 'gamma', 'ratio': 0.625, 'status': 'ok'}\n"
            "assert res['error_codes'] == {'E_ZERO_DEN': 'denominator is zero', 'E_BAD_ROW': 'invalid row'}\n"
            "out = json.load(open('metrics_out.json', encoding='utf-8'))\n"
            "assert list(out.keys()) == ['schema_version', 'count', 'items', 'error_codes'] and out == res\n"
            "audit = json.load(open('notes_audit.json', encoding='utf-8'))\n"
            "assert audit == {'file_count': 6, 'total_lines': 726}, audit\n"
            "print('PASS_T05')\n"
        )
        proc = subprocess.run([sys.executable, "-c", code], cwd=workdir, capture_output=True, text=True)
        if proc.returncode != 0 or "PASS_T05" not in proc.stdout:
            errs.append(f"verifier failed: {(proc.stderr or proc.stdout).strip()[:300]}")
        return (len(errs) == 0), errs

    return {"base_files": base_files, "prompt": prompt, "ref_files": ref_files, "verify": verify}


TASK_BUILDERS = {
    "T01_long_output_needle": _task_t01,
    "T02_multi_file_contract_fix": _task_t02,
    "T03_parallel_inspect_and_patch": _task_t03,
    "T04_error_recovery_strict_schema": _task_t04,
    "T05_long_horizon_state_retention": _task_t05,
}


def _init_git_repo(workdir: Path, msg: str) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "phase3-harness",
        "GIT_AUTHOR_EMAIL": "phase3@example.invalid",
        "GIT_COMMITTER_NAME": "phase3-harness",
        "GIT_COMMITTER_EMAIL": "phase3@example.invalid",
    }
    subprocess.run(["git", "init", "-q"], cwd=workdir, check=True, env=env)
    subprocess.run(["git", "add", "."], cwd=workdir, check=True, env=env)
    subprocess.run(["git", "commit", "-q", "-m", msg], cwd=workdir, check=True, env=env)


def materialize_task(task_id: str, out_dir: Path, include_prompt: bool = True) -> Path:
    if task_id not in TASK_BUILDERS:
        raise ValueError(f"Unknown task_id: {task_id}")
    spec = TASK_BUILDERS[task_id]()
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for rel, content in spec["base_files"].items():
        p = out_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    if include_prompt:
        (out_dir / "PROMPT.md").write_text(spec["prompt"] + "\n", encoding="utf-8")
    _init_git_repo(out_dir, f"baseline {task_id}")
    return out_dir


def verify_task(task_id: str, workdir: Path) -> Dict[str, Any]:
    if task_id not in TASK_BUILDERS:
        raise ValueError(f"Unknown task_id: {task_id}")
    spec = TASK_BUILDERS[task_id]()
    passed, errors = spec["verify"](workdir)
    diff_stat = ""
    if (workdir / ".git").exists():
        p = subprocess.run(["git", "diff", "--stat"], cwd=workdir, capture_output=True, text=True)
        diff_stat = p.stdout.strip()
    return {
        "task_id": task_id,
        "passed": passed,
        "errors": errors,
        "diff_stat": diff_stat,
    }


def self_check() -> Dict[str, Any]:
    """Verify every task fails on baseline and passes on reference oracle; verify probe materialization."""
    report: Dict[str, Any] = {"tasks": {}, "probes": {}, "ok": True}
    with tempfile.TemporaryDirectory(prefix="p3_selfcheck_") as tmp:
        root = Path(tmp)
        for tid, builder in TASK_BUILDERS.items():
            spec = builder()
            tdir = root / tid
            materialize_task(tid, tdir)
            base_res = verify_task(tid, tdir)
            for rel, content in spec["ref_files"].items():
                p = tdir / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
            ref_res = verify_task(tid, tdir)
            ok = (not base_res["passed"]) and ref_res["passed"]
            report["tasks"][tid] = {
                "baseline_fails_as_expected": not base_res["passed"],
                "reference_passes": ref_res["passed"],
                "reference_errors": ref_res["errors"],
                "ok": ok,
            }
            if not ok:
                report["ok"] = False

        for cid in sorted(PROBE_SPECS):
            pdir = root / f"probe_{cid}"
            materialize_probe(cid, pdir)
            has_prompt = (pdir / "PROMPT.md").exists()
            extra_ok = True
            if cid == "K07":
                png_bytes = (pdir / "label_k07.png").read_bytes()
                extra_ok = png_bytes.startswith(b"\x89PNG\r\n\x1a\n") and len(png_bytes) > 100
            ok = has_prompt and extra_ok
            report["probes"][cid] = {"materialized": has_prompt, "extra_ok": extra_ok, "ok": ok}
            if not ok:
                report["ok"] = False
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Phase 3 public probe & controlled task runner")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("self-check")

    p_mat = sub.add_parser("materialize")
    p_mat.add_argument("task_id", choices=sorted(TASK_BUILDERS))
    p_mat.add_argument("--out", required=True, type=Path)

    p_ver = sub.add_parser("verify")
    p_ver.add_argument("task_id", choices=sorted(TASK_BUILDERS))
    p_ver.add_argument("--workdir", required=True, type=Path)
    p_ver.add_argument("--json", action="store_true")

    p_pmat = sub.add_parser("materialize-probe")
    p_pmat.add_argument("check_id", choices=sorted(PROBE_SPECS))
    p_pmat.add_argument("--out", required=True, type=Path)

    p_pver = sub.add_parser("verify-probe")
    p_pver.add_argument("check_id", choices=sorted(PROBE_SPECS))
    p_pver.add_argument("--workdir", required=True, type=Path)
    p_pver.add_argument("--summary", type=Path, default=None)
    p_pver.add_argument("--json", action="store_true")

    args = ap.parse_args()
    if args.cmd == "list":
        print(json.dumps({"tasks": sorted(TASK_BUILDERS), "probes": sorted(PROBE_SPECS)}, indent=2))
        return 0
    if args.cmd == "self-check":
        res = self_check()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1
    if args.cmd == "materialize":
        out = materialize_task(args.task_id, args.out)
        print(str(out))
        return 0
    if args.cmd == "verify":
        res = verify_task(args.task_id, args.workdir)
        print(json.dumps(res, ensure_ascii=False, indent=2) if args.json else f"{res['task_id']}: {'PASS' if res['passed'] else 'FAIL'} {res['errors']}")
        return 0 if res["passed"] else 1
    if args.cmd == "materialize-probe":
        out = materialize_probe(args.check_id, args.out)
        print(str(out))
        return 0
    if args.cmd == "verify-probe":
        res = verify_probe(args.check_id, args.workdir, args.summary)
        print(json.dumps(res, ensure_ascii=False, indent=2) if args.json else f"{res['check_id']}: {res['suggested_state']} {res['notes']}")
        return 0 if res["ok"] else 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
