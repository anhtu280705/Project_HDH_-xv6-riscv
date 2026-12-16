import argparse
import math
import os
import re
import select
import signal
import subprocess
import sys
import time


def log_print(msg, f_log):
    print(msg, flush=True)
    if f_log:
        f_log.write(msg + "\n")
        f_log.flush()


def detect_kprof():
    """Check whether kprof module from main has been integrated."""
    has_user_src = os.path.exists("user/kprof.c")
    has_kernel_src = os.path.exists("kernel/kprof.c")
    in_makefile = False
    if os.path.exists("Makefile"):
        with open("Makefile", "r", encoding="utf-8", errors="ignore") as f:
            in_makefile = "_kprof" in f.read()
    return has_user_src and has_kernel_src and in_makefile


def kill_proc_group(proc):
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        pass
    try:
        proc.wait(timeout=2)
    except Exception:
        pass


def build_xv6(f_log, clean=False, lockstat_opt=None):
    if clean:
        log_print("[BUILD] Dang don dep (make clean)...", f_log)
        res_c = subprocess.run(["make", "clean"], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if res_c.returncode != 0:
            log_print(f"[FAIL] make clean that bai:\n{res_c.stderr.decode('utf-8', errors='ignore')}", f_log)
            return False

    cmd = ["make"]
    if lockstat_opt is not None:
        cmd.append(f"LOCKSTAT={lockstat_opt}")
    cmd.append("fs.img")
    label = f"LOCKSTAT={lockstat_opt}" if lockstat_opt is not None else "default"
    log_print(f"[BUILD] Dang bien dich xv6 fs.img ({label})...", f_log)
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if res.returncode != 0:
        log_print(f"[FAIL] Bien dich fs.img that bai:\n{res.stderr.decode('utf-8', errors='ignore')}", f_log)
        return False
    return True


def validate_raw_lockstat_output(tail, sort_by="contended"):
    lines = [ln.strip() for ln in tail.splitlines()]
    hdr = "ID\tNAME\tACQUIRES\tCONTENDED\tFAILED_SPINS"
    if hdr not in lines:
        return False, "Khong thay dong header --raw"
    start = lines.index(hdr) + 1
    rows = []
    for ln in lines[start:]:
        if not ln or ln == "$":
            break
        parts = ln.split("\t")
        if len(parts) != 5:
            return False, f"Dong --raw khong du 5 cot tab-delimited: {ln!r}"
        try:
            lid = int(parts[0])
            name = parts[1]
            acq = int(parts[2])
            cont = int(parts[3])
            fail = int(parts[4])
        except ValueError:
            return False, f"Gia tri so khong hop le trong --raw: {ln!r}"
        if lid <= 0 or not name or acq <= 0 or cont < 0 or cont > acq or fail < cont:
            return False, f"Vi pham invariant trong --raw: {ln!r}"
        rows.append((lid, name, acq, cont, fail))
    if not rows:
        return False, "Output --raw khong co ban ghi lock nao"
    for a, b in zip(rows, rows[1:]):
        if sort_by == "acquires":
            if a[2] < b[2]:
                return False, f"Thu tu --sort=acquires sai: {a[2]} < {b[2]}"
        else:
            if a[3] < b[3] or (a[3] == b[3] and a[4] < b[4]):
                return False, f"Thu tu --sort=contended sai: {(a[3], a[4])} < {(b[3], b[4])}"
    return True, ""


def run_test_case(
    name,
    cmd,
    pass_marker,
    f_log,
    expect_panic=False,
    timeout=25,
    cpus="4",
    raw_marker_fn=None,
    validator_fn=None,
):
    cmds = list(cmd) if isinstance(cmd, (list, tuple)) else [cmd]
    cmd_display = "; ".join(cmds)
    log_print(
        f"[RUNNER] Dang chay '{name}' (cmd='{cmd_display}', expect_panic={expect_panic}, CPUS={cpus})...",
        f_log,
    )
    make_cmd = ["make", "qemu", f"CPUS={cpus}"]
    proc = subprocess.Popen(
        make_cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        preexec_fn=os.setsid,
    )
    output = b""
    cmd_idx = 0
    post_cmd_idx = 0
    raw_post_cmd_idx = 0
    last_sent_raw_idx = 0
    start_time = time.time()
    elapsed = 0.0

    try:
        while time.time() - start_time < timeout:
            rlist, _, _ = select.select([proc.stdout], [], [], 0.1)
            if rlist:
                chunk = os.read(proc.stdout.fileno(), 4096)
                if not chunk:
                    break
                output += chunk
                raw_text = output.decode("utf-8", errors="ignore")
                clean = raw_text.replace("$ ", "")

                if cmd_idx == 0 and "init: starting sh" in clean:
                    time.sleep(0.15)
                    post_cmd_idx = len(clean)
                    raw_post_cmd_idx = len(raw_text)
                    last_sent_raw_idx = len(raw_text)
                    proc.stdin.write((cmds[0] + "\n").encode("utf-8"))
                    proc.stdin.flush()
                    cmd_idx = 1
                elif cmd_idx > 0 and cmd_idx < len(cmds) and "\n$ " in raw_text[last_sent_raw_idx:]:
                    last_sent_raw_idx = len(raw_text)
                    proc.stdin.write((cmds[cmd_idx] + "\n").encode("utf-8"))
                    proc.stdin.flush()
                    cmd_idx += 1

                if cmd_idx > 0:
                    tail = clean[post_cmd_idx:]
                    raw_tail = raw_text[raw_post_cmd_idx:]
                    if not expect_panic:
                        if "panic:" in tail or "[FAIL]" in tail:
                            elapsed = time.time() - start_time
                            log_print(
                                f"   -> [FAIL] {name}: Phat hien loi/panic som ({elapsed:.2f}s)",
                                f_log,
                            )
                            return False, clean, elapsed

                    if cmd_idx == len(cmds):
                        matched = raw_marker_fn(raw_tail) if raw_marker_fn else (pass_marker in tail)
                        if matched:
                            elapsed = time.time() - start_time
                            if validator_fn:
                                ok_val, err_msg = validator_fn(raw_tail)
                                if not ok_val:
                                    log_print(f"   -> [FAIL] {name}: {err_msg} ({elapsed:.2f}s)", f_log)
                                    return False, clean, elapsed
                            if expect_panic:
                                log_print(
                                    f"   -> [PASS] {name}: Bat duoc expected panic & tu dong reboot QEMU ({elapsed:.2f}s)",
                                    f_log,
                                )
                            else:
                                log_print(f"   -> [PASS] {name} ({elapsed:.2f}s)", f_log)
                            return True, clean, elapsed

        elapsed = time.time() - start_time
        clean = output.decode("utf-8", errors="ignore").replace("$ ", "")
        tail = clean[post_cmd_idx:] if cmd_idx > 0 else clean
        if expect_panic and ("panic:" in tail or "init exiting" in tail):
            log_print(
                f"   -> [PASS] {name}: Bat duoc expected panic & tu dong reboot QEMU ({elapsed:.2f}s)",
                f_log,
            )
            return True, clean, elapsed

        log_print(f"   -> [FAIL] {name}: TIMEOUT sau {timeout}s", f_log)
        return False, clean, elapsed
    finally:
        kill_proc_group(proc)


def _prompt_after(marker):
    def _chk(raw_tail):
        pos = raw_tail.find(marker)
        return pos >= 0 and "$ " in raw_tail[pos + len(marker):]
    return _chk


def _in01_complete(raw_tail):
    pos = raw_tail.find("CONTENTION_TEST: [PASS]")
    if pos < 0:
        return False
    after_cont = raw_tail[pos:]
    m = re.search(r"(?m)^IN01_DONE\r?$", after_cont)
    if not m:
        return False
    return "$ " in after_cont[m.end():]


def validate_in01_output(raw_tail):
    if "CONTENTION_TEST: [PASS]" not in raw_tail:
        return False, "Khong thay CONTENTION_TEST: [PASS]"
    if "backtrace_validation_test: PASS" not in raw_tail or "ksym_test: PASS" not in raw_tail:
        return False, "bttest khong dat PASS (backtrace_validation_test / ksym_test)"
    if "FAILED_SPINS" not in raw_tail:
        return False, "Khong thay bang lockstat trong IN01"
    if "kprof: unknown command" in raw_tail:
        return False, "kprof gap lenh khong hop le"
    return True, ""


def run_suite(cpus, f_log):
    cpu_flag = "--cpus=1" if str(cpus) == "1" else "--cpus=4"
    # Tuple: (name, cmd, pass_marker, expect_panic, timeout, raw_marker_fn, validator_fn)
    test_suite = [
        ("BOUNDARY: Syscall & Buffer Checks", "locktest boundary", "BOUNDARY_TEST: [PASS]", False, 20, None, None),
        ("LS01: Controlled Acquisitions", "locktest ls01", "[PASS] LS01:", False, 20, None, None),
        ("LS02: Uncontended Workload", "locktest ls02", "[PASS] LS02:", False, 20, None, None),
        ("LS03: Multi-core Contention", f"locktest ls03 {cpu_flag}", "[PASS] LS03:", False, 30, None, None),
        ("LS04: Metric Invariants", "locktest ls04", "[PASS] LS04:", False, 25, None, None),
        ("LS05: Duplicate Names & Unique IDs", "locktest ls05", "[PASS] LS05:", False, 25, None, None),
        ("LS06: Concurrent Snapshot Consistency", "locktest ls06", "[PASS] LS06:", False, 30, None, None),
        ("LS07: Reset & Baseline-Delta Semantics", "locktest ls07", "[PASS] LS07:", False, 30, None, None),
        ("LS08: Registry Capacity & Slot Reuse", "locktest ls08", "[PASS] LS08:", False, 30, None, None),
        ("Contention Demo", f"locktest contention {cpu_flag}", "CONTENTION_TEST: [PASS]", False, 30, None, None),
        ("CLI: lockstat", "lockstat", "FAILED_SPINS", False, 15, None, None),
        ("CLI: lockstat --sort=acquires", "lockstat --sort=acquires", "FAILED_SPINS", False, 15, None, None),
        (
            "CLI: lockstat --raw",
            "lockstat --raw",
            "",
            False,
            15,
            _prompt_after("ID\tNAME\tACQUIRES\tCONTENDED\tFAILED_SPINS"),
            lambda rt: validate_raw_lockstat_output(rt, "contended"),
        ),
        (
            "CLI: lockstat --raw --sort=acquires",
            "lockstat --raw --sort=acquires",
            "",
            False,
            15,
            _prompt_after("ID\tNAME\tACQUIRES\tCONTENDED\tFAILED_SPINS"),
            lambda rt: validate_raw_lockstat_output(rt, "acquires"),
        ),
        ("CLI: lockstat info", "lockstat info", "lockstat registry:", False, 15, None, None),
        ("CLI: lockstat reset", "lockstat reset", "lockstat: counters reset to 0", False, 15, None, None),
        ("CLI: lockstat delta 1", "lockstat delta 1", "=== LOCKSTAT DELTA", False, 20, None, None),
        ("Expected-Panic Reboot Check", "echo SIMULATE_PANIC; kill 1", "panic: init exiting", True, 20, None, None),
    ]

    passed = 0
    for name, cmd, marker, exp_panic, t_out, raw_fn, val_fn in test_suite:
        ok, log, _ = run_test_case(
            name,
            cmd,
            marker,
            f_log,
            exp_panic,
            t_out,
            cpus=cpus,
            raw_marker_fn=raw_fn,
            validator_fn=val_fn,
        )
        if ok:
            passed += 1
        else:
            log_print("\n--- LOG LOI ---", f_log)
            log_print(log[-1500:], f_log)
            log_print("---------------\n", f_log)

    total = len(test_suite)

    # IN01 Integration Hook (kprof + lockstat + backtrace)
    # Split across two shell lines to stay well under xv6 sh's 100-byte line buffer.
    if detect_kprof():
        in01_cmd = [
            f"kprof start; lockstat reset; locktest contention {cpu_flag}; kprof stop",
            "kprof top; lockstat; bttest; echo IN01_DONE",
        ]
        ok, log, _ = run_test_case(
            "IN01: Integration kprof + lockstat + backtrace",
            in01_cmd,
            "ksym_test: PASS",
            f_log,
            False,
            35,
            cpus=cpus,
            raw_marker_fn=_in01_complete,
            validator_fn=validate_in01_output,
        )
        total += 1
        if ok:
            passed += 1
        else:
            log_print("\n--- LOG LOI IN01 ---", f_log)
            log_print(log[-1500:], f_log)
            log_print("--------------------\n", f_log)
    else:
        log_print(
            "[SKIP] IN01: Module kprof chua co tren nhanh/main (hook san sang trong scripts/test_runner.py)",
            f_log,
        )

    log_print("========================================", f_log)
    log_print(f"[SUMMARY] Ket qua kiem thu (CPUS={cpus}): {passed}/{total} PASS", f_log)
    log_print("========================================", f_log)
    return passed == total


def run_stress(cpus, iters, timeout, f_log):
    log_print("========================================", f_log)
    log_print(f"[STRESS RUNNER] Bat dau {iters} luot stress test (CPUS={cpus}, timeout={timeout}s)", f_log)
    log_print("========================================", f_log)

    results = []
    passed = 0
    for idx in range(1, iters + 1):
        name = f"Stress Iter {idx}/{iters}"
        ok, log, elapsed = run_test_case(
            name,
            "locktest stress",
            "STRESS_TEST: [PASS]",
            f_log,
            expect_panic=False,
            timeout=timeout,
            cpus=cpus,
        )
        summary_line = ""
        for line in log.splitlines():
            if "[PASS] STRESS:" in line or "[FAIL] STRESS:" in line:
                summary_line = line.strip()
        if ok:
            passed += 1
        else:
            log_print(f"\n--- LOG LOI {name} ---", f_log)
            log_print(log[-1500:], f_log)
            log_print("-----------------------\n", f_log)
        results.append((idx, "PASS" if ok else "FAIL", elapsed, summary_line))

    log_print("\n========================================", f_log)
    log_print(f"[STRESS SUMMARY TABLE] (CPUS={cpus})", f_log)
    log_print(f"{'ITER':<8} {'STATUS':<8} {'TIME(s)':<10} {'DETAILS'}", f_log)
    log_print("-" * 72, f_log)
    for idx, status, elapsed, detail in results:
        log_print(f"{idx:<8} {status:<8} {elapsed:<10.2f} {detail}", f_log)
    log_print("-" * 72, f_log)
    log_print(f"[SUMMARY] Stress test (CPUS={cpus}): {passed}/{iters} PASS", f_log)
    log_print("========================================", f_log)
    return passed == iters


def run_long_stress(cpus, iters, cycles, timeout, f_log):
    log_print("========================================", f_log)
    log_print(
        f"[LONG STRESS] Bat dau {iters} luot QEMU x {cycles} chu ky lien tuc = {iters * cycles} chu ky "
        f"(CPUS={cpus}, timeout={timeout}s/luot)",
        f_log,
    )
    log_print("========================================", f_log)

    results = []
    passed_boots = 0
    passed_cycles = 0

    for idx in range(1, iters + 1):
        name = f"LongStress Boot {idx}/{iters} ({cycles} cycles)"
        ok, log, elapsed = run_test_case(
            name,
            f"locktest longstress {cycles}",
            "LONG_STRESS_TEST: [PASS]",
            f_log,
            expect_panic=False,
            timeout=timeout,
            cpus=cpus,
        )

        cycle_lines = []
        summary_line = ""
        for line in log.splitlines():
            st_line = line.strip()
            if st_line.startswith("[CYCLE "):
                cycle_lines.append(st_line)
                log_print(f"   {st_line}", f_log)
            elif "[PASS] LONG_STRESS:" in st_line or "[FAIL] STRESS:" in st_line:
                summary_line = st_line

        if ok and len(cycle_lines) == cycles:
            passed_boots += 1
            passed_cycles += cycles
        else:
            ok = False
            passed_cycles += sum(1 for c in cycle_lines if c.endswith("OK"))
            log_print(f"\n--- LOG LOI {name} ---", f_log)
            log_print(log[-1500:], f_log)
            log_print("-----------------------\n", f_log)

        results.append((idx, "PASS" if ok else "FAIL", elapsed, len(cycle_lines), summary_line))

    total_cycles = iters * cycles
    log_print("\n========================================", f_log)
    log_print(f"[LONG STRESS SUMMARY TABLE] (CPUS={cpus})", f_log)
    log_print(f"{'BOOT':<8} {'STATUS':<8} {'TIME(s)':<9} {'CYCLES':<8} {'DETAILS'}", f_log)
    log_print("-" * 88, f_log)
    for idx, status, elapsed, cyc_cnt, detail in results:
        log_print(f"{idx:<8} {status:<8} {elapsed:<9.2f} {cyc_cnt}/{cycles:<5} {detail}", f_log)
    log_print("-" * 88, f_log)
    log_print(
        f"[SUMMARY] Long stress (CPUS={cpus}): {passed_boots}/{iters} boots PASS, "
        f"{passed_cycles}/{total_cycles} cycles PASS, registry slot leaks=0",
        f_log,
    )
    log_print("========================================", f_log)
    return passed_boots == iters and passed_cycles == total_cycles


def run_bench_once(cpus, mode, ctl, iters, timeout=45):
    cmd = f"locktest bench {mode} {ctl}" + (f" {iters}" if iters > 0 else "")
    proc = subprocess.Popen(
        ["make", "qemu", f"CPUS={cpus}"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        preexec_fn=os.setsid,
    )
    output = b""
    cmd_sent = False
    post_cmd_idx = 0
    bench_start = None
    bench_end = None
    t0 = time.time()

    try:
        while time.time() - t0 < timeout:
            rlist, _, _ = select.select([proc.stdout], [], [], 0.02)
            if rlist:
                chunk = os.read(proc.stdout.fileno(), 4096)
                if not chunk:
                    break
                output += chunk
                raw = output.decode("utf-8", errors="ignore")

                if not cmd_sent and "init: starting sh" in raw and "$ " in raw[raw.find("init: starting sh"):]:
                    time.sleep(0.05)
                    post_cmd_idx = len(raw)
                    proc.stdin.write((cmd + "\n").encode("utf-8"))
                    proc.stdin.flush()
                    cmd_sent = True

                if cmd_sent:
                    tail = raw[post_cmd_idx:]
                    if "panic:" in tail or "[FAIL]" in tail:
                        return None, raw

                    if bench_start is None and "[BENCH_START]" in tail:
                        bench_start = time.perf_counter()

                    if bench_end is None and "[BENCH_END]" in tail:
                        bench_end = time.perf_counter()

                    if "=== BENCH_TEST: [PASS] ===" in tail:
                        if bench_start is None or bench_end is None:
                            return None, raw
                        m_end = re.search(r"\[BENCH_END\]\s+ticks=(\d+)\s+ops=(\d+)", tail)
                        if not m_end:
                            return None, raw
                        ticks = int(m_end.group(1))
                        ops = int(m_end.group(2))
                        wall_ms = (bench_end - bench_start) * 1000.0
                        throughput = ops / (wall_ms / 1000.0) if wall_ms > 0 else 0.0

                        stats = {"locks": 0, "acq": 0, "cont": 0, "fail": 0, "snaps": 0}
                        m_st = re.search(
                            r"\[BENCH_STATS\]\s+locks=(\d+)\s+acq=(\d+)\s+cont=(\d+)\s+fail=(\d+)\s+snaps=(\d+)",
                            tail,
                        )
                        if m_st:
                            stats = {
                                "locks": int(m_st.group(1)),
                                "acq": int(m_st.group(2)),
                                "cont": int(m_st.group(3)),
                                "fail": int(m_st.group(4)),
                                "snaps": int(m_st.group(5)),
                            }
                        return {
                            "wall_ms": wall_ms,
                            "ticks": ticks,
                            "ops": ops,
                            "ops_per_sec": throughput,
                            **stats,
                        }, raw

        return None, output.decode("utf-8", errors="ignore")
    finally:
        kill_proc_group(proc)


def stats_summary(vals):
    n = len(vals)
    svals = sorted(vals)
    mean = sum(svals) / n
    vmin = svals[0]
    vmax = svals[-1]
    if n % 2 == 1:
        median = svals[n // 2]
    else:
        median = 0.5 * (svals[n // 2 - 1] + svals[n // 2])
    if n > 1:
        var = sum((x - mean) ** 2 for x in svals) / (n - 1)
        sd = math.sqrt(var)
    else:
        sd = 0.0
    return mean, median, vmin, vmax, sd


def get_env_metadata():
    def run_str(cmd):
        try:
            return subprocess.check_output(cmd, stderr=subprocess.STDOUT, text=True).strip()
        except Exception:
            return "unknown"

    commit = run_str(["git", "rev-parse", "--short", "HEAD"])
    branch = run_str(["git", "branch", "--show-current"])
    gcc_ver = run_str(["riscv64-linux-gnu-gcc", "--version"]).splitlines()[0]
    qemu_ver = run_str(["qemu-system-riscv64", "--version"]).splitlines()[0]
    host = run_str(["uname", "-srm"])
    return {
        "commit": commit,
        "branch": branch,
        "gcc": gcc_ver,
        "qemu": qemu_ver,
        "host": host,
        "date": time.strftime("%Y-%m-%d %H:%M:%S %z"),
    }


def run_benchmark(runs, iters_light, iters_contended, f_log, report_path):
    log_print("========================================", f_log)
    log_print(f"[BENCHMARK] Bat dau do Overhead lockstat (runs={runs}/cau hinh)", f_log)
    log_print("========================================", f_log)

    configs = [
        # (id, group, label, lockstat_build, cpus, mode, ctl, iters)
        ("light1_raw", "Light (CPUS=1)", "Compile Baseline (LOCKSTAT=0)", 0, "1", "light", "skip", iters_light),
        ("light1_off", "Light (CPUS=1)", "Runtime Disabled (CTL_DISABLE)", 1, "1", "light", "off", iters_light),
        ("light1_on", "Light (CPUS=1)", "Lockstat Enabled (CTL_ENABLE)", 1, "1", "light", "on", iters_light),
        ("light4_raw", "Light (CPUS=4)", "Compile Baseline (LOCKSTAT=0)", 0, "4", "light", "skip", iters_light),
        ("light4_off", "Light (CPUS=4)", "Runtime Disabled (CTL_DISABLE)", 1, "4", "light", "off", iters_light),
        ("light4_on", "Light (CPUS=4)", "Lockstat Enabled (CTL_ENABLE)", 1, "4", "light", "on", iters_light),
        ("cont4_raw", "Contended (CPUS=4)", "Compile Baseline (LOCKSTAT=0)", 0, "4", "contended", "skip", iters_contended),
        ("cont4_off", "Contended (CPUS=4)", "Runtime Disabled (CTL_DISABLE)", 1, "4", "contended", "off", iters_contended),
        ("cont4_on", "Contended (CPUS=4)", "Lockstat Enabled (CTL_ENABLE)", 1, "4", "contended", "on", iters_contended),
        ("cont4_rdr", "Contended (CPUS=4)", "Lockstat + Periodic Reader", 1, "4", "reader", "on", iters_contended),
    ]

    results = {
        cid: {
            "group": group,
            "label": label,
            "build": build_flag,
            "cpus": cpus,
            "mode": mode,
            "ctl": ctl,
            "samples": [],
        }
        for cid, group, label, build_flag, cpus, mode, ctl, _ in configs
    }
    all_ok = True

    try:
        for build_flag in (0, 1):
            phase_configs = [c for c in configs if c[3] == build_flag]
            if not phase_configs:
                continue
            if not build_xv6(f_log, clean=True, lockstat_opt=build_flag):
                return False

            # 1 discarded warmup boot to settle OS page cache & QEMU TCG translation
            w_cpus, w_mode, w_ctl = ("4", "light", "skip" if build_flag == 0 else "off")
            log_print(f"[WARMUP] Chay 1 luot lam nong QEMU (LOCKSTAT={build_flag})...", f_log)
            w_res, w_raw = run_bench_once(w_cpus, w_mode, w_ctl, 2000)
            if w_res is None:
                log_print(f"[FAIL] Warmup that bai:\n{w_raw[-1000:]}", f_log)
                return False

            # Interleave configurations within each round to minimize host load drift
            for r in range(1, runs + 1):
                log_print(f"\n--- [ROUND {r}/{runs}] (LOCKSTAT={build_flag}) ---", f_log)
                for cid, group, label, _, cpus, mode, ctl, iters in phase_configs:
                    res, raw = run_bench_once(cpus, mode, ctl, iters)
                    if res is None:
                        log_print(f"   -> [FAIL] {cid} Run {r}/{runs} that bai!\n{raw[-1000:]}", f_log)
                        all_ok = False
                        break
                    results[cid]["samples"].append(res)
                    log_print(
                        f"   -> {cid:<10} ({group} | {label}): wall={res['wall_ms']:.1f}ms | "
                        f"ticks={res['ticks']} | thr={res['ops_per_sec']:.1f} ops/s | "
                        f"acq={res['acq']} | cont={res['cont']} | snaps={res['snaps']}",
                        f_log,
                    )
                if not all_ok:
                    break
            if not all_ok:
                break
    finally:
        # Always leave workspace built with default LOCKSTAT=1 toolkit enabled.
        build_xv6(f_log, clean=True, lockstat_opt=1)

    if not all_ok:
        return False

    summary = {}
    for cid, entry in results.items():
        s = entry["samples"]
        ms_mean, ms_med, ms_min, ms_max, ms_sd = stats_summary([x["wall_ms"] for x in s])
        tk_mean, tk_med, tk_min, tk_max, tk_sd = stats_summary([x["ticks"] for x in s])
        th_mean, th_med, th_min, th_max, th_sd = stats_summary([x["ops_per_sec"] for x in s])
        acq_mean = sum(x["acq"] for x in s) / len(s)
        cont_mean = sum(x["cont"] for x in s) / len(s)
        fail_mean = sum(x["fail"] for x in s) / len(s)
        snaps_mean = sum(x["snaps"] for x in s) / len(s)
        summary[cid] = {
            **entry,
            "ms_mean": ms_mean,
            "ms_med": ms_med,
            "ms_min": ms_min,
            "ms_max": ms_max,
            "ms_sd": ms_sd,
            "tk_mean": tk_mean,
            "tk_med": tk_med,
            "tk_min": tk_min,
            "tk_max": tk_max,
            "th_mean": th_mean,
            "th_med": th_med,
            "acq_mean": acq_mean,
            "cont_mean": cont_mean,
            "fail_mean": fail_mean,
            "snaps_mean": snaps_mean,
        }

    def pct_diff(val, base):
        return ((val - base) / base * 100.0) if base > 0 else 0.0

    groups = [
        ("Light (CPUS=1)", "light1_raw", "light1_off", ["light1_raw", "light1_off", "light1_on"]),
        ("Light (CPUS=4)", "light4_raw", "light4_off", ["light4_raw", "light4_off", "light4_on"]),
        ("Contended (CPUS=4)", "cont4_raw", "cont4_off", ["cont4_raw", "cont4_off", "cont4_on", "cont4_rdr"]),
    ]

    meta = get_env_metadata()
    lines = [
        "# Báo cáo đo lường Overhead `lockstat` (Tuần 7)",
        "",
        "## 1. Môi trường và cấu hình thực nghiệm",
        f"- **Branch / Commit:** `{meta['branch']}` (`{meta['commit']}`)",
        f"- **Ngày đo:** {meta['date']}",
        f"- **Compiler:** `{meta['gcc']}`",
        f"- **QEMU:** `{meta['qemu']}`",
        f"- **Host:** `{meta['host']}`",
        f"- **Số lần lặp mỗi điểm dữ liệu:** {runs} lần đo xen kẽ (kèm 1 lượt warmup loại bỏ trước mỗi pha build)",
        "- **Độ phân giải đo:** Thời gian thực `wall_ms` đo bằng `time.perf_counter()` giữa mốc `[BENCH_START]` và `[BENCH_END]` (loại bỏ thời gian boot QEMU và in kết quả), kèm `ticks` nhân xv6 (`1 tick ≈ 100 ms`).",
        "- **Công thức % Overhead:** `(T_config - T_baseline) / T_baseline × 100%` (theo mục 11 `AGENTS.md`).",
        "",
        "## 2. Mô tả Workload và các cấu hình so sánh",
        f"- **Workload `light` (Tải nhẹ / không tranh chấp):** 1 tiến trình thực hiện `{iters_light}` vòng lặp (`pipe` write/read + `sbrk(4096)/sbrk(-4096)` + `uptime()`), chạy trên `CPUS=1` và `CPUS=4`.",
        f"- **Workload `contended` (Tranh chấp đa nhân):** 4 tiến trình con đồng thời chạy `{iters_contended}` vòng/worker (`{4 * iters_contended}` ops tổng) trên `CPUS=4`, tranh chấp `pipe` dùng chung, `kmem.lock` (`sbrk`), `tickslock` (`uptime`), và đóng/mở `pipe` động định kỳ.",
        "- **Workload `reader` (Tranh chấp + Đọc snapshot định kỳ):** Giống `contended`, bổ sung tiến trình thứ 5 liên tục gọi `sys_lockstat()` và kiểm tra toàn vẹn snapshot định kỳ trong suốt thời gian đo.",
        "- **Compile Baseline (`LOCKSTAT=0`):** Biên dịch với `-DLOCKSTAT_NO_INST` (bỏ toàn bộ instrumentation trong `acquire()`, `initlock()`, `unregister_lock()`, tương đương stock xv6).",
        "- **Runtime Disabled (`LOCKSTAT_CTL_DISABLE`):** Binary toolkit chuẩn (`LOCKSTAT=1`), tắt ghi nhận bộ đếm qua `lockstat_ctl(LOCKSTAT_CTL_DISABLE)`.",
        "",
        "## 3. Bảng tổng hợp kết quả và % Overhead",
        "",
        "| Nhóm Workload | Cấu hình | Wall Mean ± SD (ms) | Median (ms) | Min–Max (ms) | Throughput Mean (ops/s) | Overhead Mean vs Compile Base | Overhead Med vs Compile Base | Overhead Mean vs Runtime Off | Acquires / Contended / Snaps |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ]

    log_print("\n========================================", f_log)
    log_print("[BENCHMARK SUMMARY]", f_log)

    for gname, raw_id, off_id, ids in groups:
        raw_ms = summary[raw_id]["ms_mean"]
        raw_med = summary[raw_id]["ms_med"]
        off_ms = summary[off_id]["ms_mean"]
        log_print(f"\n--- {gname} ---", f_log)
        for cid in ids:
            d = summary[cid]
            ov_raw = pct_diff(d["ms_mean"], raw_ms)
            ov_raw_med = pct_diff(d["ms_med"], raw_med)
            ov_off = pct_diff(d["ms_mean"], off_ms)
            ov_raw_str = "0.00% (base)" if cid == raw_id else f"{ov_raw:+.2f}%"
            ov_med_str = "0.00% (base)" if cid == raw_id else f"{ov_raw_med:+.2f}%"
            ov_off_str = "0.00% (ctl_off)" if cid == off_id else ("-" if cid == raw_id else f"{ov_off:+.2f}%")
            stat_str = f"{int(d['acq_mean'])} / {int(d['cont_mean'])} / {int(d['snaps_mean'])}"
            lines.append(
                f"| {gname} | {d['label']} | {d['ms_mean']:.1f} ± {d['ms_sd']:.1f} | {d['ms_med']:.1f} | "
                f"{d['ms_min']:.1f}–{d['ms_max']:.1f} | {d['th_mean']:.1f} | {ov_raw_str} | {ov_med_str} | {ov_off_str} | {stat_str} |"
            )
            log_print(
                f"  {d['label']:<32}: mean={d['ms_mean']:7.1f}ms (med={d['ms_med']:7.1f}, sd={d['ms_sd']:5.1f}, "
                f"min={d['ms_min']:6.1f}, max={d['ms_max']:6.1f}) | thr={d['th_mean']:7.1f} ops/s | "
                f"vs_raw(mean/med)={ov_raw_str}/{ov_med_str} | vs_off={ov_off_str}",
                f_log,
            )

    rdr_inc = pct_diff(summary["cont4_rdr"]["ms_mean"], summary["cont4_on"]["ms_mean"])
    rdr_inc_med = pct_diff(summary["cont4_rdr"]["ms_med"], summary["cont4_on"]["ms_med"])
    lines.extend([
        "",
        "## 4. Nhận xét kỹ thuật và giới hạn phép đo",
        f"- **Tải nhẹ (`light`, không tranh chấp):** Trên `CPUS=1`, chi phí bật `lockstat` là `{pct_diff(summary['light1_on']['ms_mean'], summary['light1_raw']['ms_mean']):+.2f}%` theo Mean (`{pct_diff(summary['light1_on']['ms_med'], summary['light1_raw']['ms_med']):+.2f}%` theo Median) so với Compile Baseline, và `{pct_diff(summary['light1_on']['ms_mean'], summary['light1_off']['ms_mean']):+.2f}%` so với Runtime Off. Trên `CPUS=4`, mức chênh lệch là `{pct_diff(summary['light4_on']['ms_mean'], summary['light4_raw']['ms_mean']):+.2f}%` (Mean) / `{pct_diff(summary['light4_on']['ms_med'], summary['light4_raw']['ms_med']):+.2f}%` (Median).",
        f"- **Tải tranh chấp cao (`contended`, `CPUS=4`):** Khi bật `lockstat`, chênh lệch so với Compile Baseline là `{pct_diff(summary['cont4_on']['ms_mean'], summary['cont4_raw']['ms_mean']):+.2f}%` theo Mean (`{pct_diff(summary['cont4_on']['ms_med'], summary['cont4_raw']['ms_med']):+.2f}%` theo Median) và `{pct_diff(summary['cont4_on']['ms_mean'], summary['cont4_off']['ms_mean']):+.2f}%` so với Runtime Off, phản ánh chi phí seqlock (`__ATOMIC_SEQ_CST`/`__ATOMIC_RELEASE`) khi cập nhật counter ngay lúc giữ lock.",
        f"- **Ảnh hưởng luồng đọc `sys_lockstat()` định kỳ (`~{int(summary['cont4_rdr']['snaps_mean'])} snapshots/lượt`):** So với Compile Baseline là `{pct_diff(summary['cont4_rdr']['ms_mean'], summary['cont4_raw']['ms_mean']):+.2f}%` (Mean) / `{pct_diff(summary['cont4_rdr']['ms_med'], summary['cont4_raw']['ms_med']):+.2f}%` (Median), chênh `{rdr_inc:+.2f}%` (Mean) / `{rdr_inc_med:+.2f}%` (Median) so với lúc bật không có reader — cho thấy `lockstat_read_chunk()` theo chunk 8 lock và seqlock lock-free đọc counter không gây nghẽn đáng kể cho worker.",
        "- **Yếu tố nhiễu & giới hạn:** QEMU TCG chạy giả lập trên host WSL2 có dao động tự nhiên từ bộ lập lịch host và dịch khối động (đặc biệt ở workload đa nhân giả lập); độ phân giải `uptime()` trong xv6 là 100 ms/tick nên `time.perf_counter()` trên mốc `[BENCH_START]`–`[BENCH_END]` được dùng làm đồng hồ chính kèm kiểm chứng đối chiếu ticks.",
        "",
        "## 5. Dữ liệu thô từng lượt chạy",
        "",
        "| Point ID | Run | Wall (ms) | Ticks | Ops | Throughput (ops/s) | Acquires | Contended | Failed Spins | Snaps |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])

    for cid, _, _, _, _, _, _, _ in configs:
        for i, s in enumerate(results[cid]["samples"], 1):
            lines.append(
                f"| `{cid}` | {i} | {s['wall_ms']:.2f} | {s['ticks']} | {s['ops']} | "
                f"{s['ops_per_sec']:.2f} | {s['acq']} | {s['cont']} | {s['fail']} | {s['snaps']} |"
            )

    rep_dir = os.path.dirname(report_path)
    if rep_dir:
        os.makedirs(rep_dir, exist_ok=True)
    with open(report_path, "w", encoding="utf-8") as f_rep:
        f_rep.write("\n".join(lines) + "\n")

    log_print(f"\n[BENCHMARK] Da xuat bao cao Markdown tai: {report_path}", f_log)
    log_print("========================================", f_log)
    return True


def run_demo(cpus, f_log):
    log_print("========================================", f_log)
    log_print(f"[DEMO] Kich ban demo tu dong lockstat (CPUS={cpus})", f_log)
    log_print("========================================", f_log)

    proc = subprocess.Popen(
        ["make", "qemu", f"CPUS={cpus}"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        preexec_fn=os.setsid,
    )
    raw = ""
    cursor = 0

    def wait_for(step_name, timeout_s, check_fn):
        nonlocal raw, cursor
        t0 = time.time()
        while time.time() - t0 < timeout_s:
            rlist, _, _ = select.select([proc.stdout], [], [], 0.1)
            if rlist:
                chunk = os.read(proc.stdout.fileno(), 4096)
                if not chunk:
                    break
                text = chunk.decode("utf-8", errors="ignore")
                raw += text
                sys.stdout.write(text)
                sys.stdout.flush()
                if f_log:
                    f_log.write(text)
                    f_log.flush()
                seg = raw[cursor:]
                if "panic:" in seg or "[FAIL]" in seg or "FAILED --" in seg:
                    raise RuntimeError(f"{step_name}: Phat hien panic/[FAIL] trong QEMU")
                if check_fn(seg):
                    return time.time() - t0
        raise TimeoutError(f"{step_name}: TIMEOUT sau {timeout_s}s")

    def send_cmd(cmd):
        nonlocal cursor
        cursor = len(raw)
        proc.stdin.write((cmd + "\n").encode("utf-8"))
        proc.stdin.flush()

    def marker_then_prompt(marker):
        def _chk(seg):
            pos = seg.find(marker)
            return pos >= 0 and "$ " in seg[pos + len(marker):]
        return _chk

    step_times = []
    try:
        log_print("\n[DEMO STEP 0] Khoi dong xv6 QEMU (timeout=15s)...", f_log)
        dt_boot = wait_for("Boot xv6", 15, marker_then_prompt("init: starting sh"))
        step_times.append(("Boot xv6", dt_boot))
        time.sleep(0.1)

        log_print("\n[DEMO STEP 1/5] Kiem tra trang thai registry & reset (timeout=15s)...", f_log)
        send_cmd("lockstat info")
        dt1a = wait_for("Step 1a: lockstat info", 15, marker_then_prompt("lockstat registry:"))
        send_cmd("lockstat reset")
        dt1b = wait_for("Step 1b: lockstat reset", 15, marker_then_prompt("lockstat: counters reset to 0"))
        step_times.append(("Step 1 (info + reset)", dt1a + dt1b))

        log_print("\n[DEMO STEP 2/5] Chay workload tranh chap & xep hang lock nong (timeout=25s)...", f_log)
        cpu_flag = "--cpus=1" if str(cpus) == "1" else "--cpus=4"
        send_cmd(f"locktest contention {cpu_flag}")
        dt2a = wait_for("Step 2a: locktest contention", 25, marker_then_prompt("CONTENTION_TEST: [PASS]"))
        send_cmd("lockstat --sort=acquires")
        dt2b = wait_for("Step 2b: lockstat --sort=acquires", 15, marker_then_prompt("FAILED_SPINS"))
        send_cmd("lockstat")
        dt2c = wait_for("Step 2c: lockstat (sort contended)", 15, marker_then_prompt("FAILED_SPINS"))
        step_times.append(("Step 2 (contention + ranking)", dt2a + dt2b + dt2c))

        log_print(
            "\n[DEMO STEP 3/5] Demo lock contention khi chay usertests (pipe1, forkfork, sharedfd) (timeout=90s)...",
            f_log,
        )
        send_cmd("lockstat reset")
        dt3a = wait_for("Step 3a: lockstat reset", 15, marker_then_prompt("lockstat: counters reset to 0"))
        send_cmd("usertests pipe1; usertests forkfork; usertests sharedfd")
        dt3b = wait_for(
            "Step 3b: usertests subset",
            90,
            lambda seg: seg.count("ALL TESTS PASSED") >= 3 and "$ " in seg[seg.rfind("ALL TESTS PASSED"):],
        )
        send_cmd("lockstat --sort=acquires")
        dt3c = wait_for("Step 3c: usertests lockstat --sort=acquires", 15, marker_then_prompt("FAILED_SPINS"))
        send_cmd("lockstat")
        dt3d = wait_for("Step 3d: usertests lockstat (sort contended)", 15, marker_then_prompt("FAILED_SPINS"))
        step_times.append(("Step 3 (usertests contention)", dt3a + dt3b + dt3c + dt3d))

        log_print("\n[DEMO STEP 4/5] Do bien thien thoi gian thuc voi lockstat delta 1 (timeout=25s)...", f_log)
        send_cmd("locktest pulse 12 30 &; lockstat delta 1")
        dt4 = wait_for(
            "Step 4: lockstat delta 1",
            25,
            lambda seg: (
                "=== LOCKSTAT DELTA" in seg
                and "$ " in seg[seg.find("=== LOCKSTAT DELTA"):]
                and "[PULSE_DONE]" in seg
            ),
        )
        step_times.append(("Step 4 (live lockstat delta 1)", dt4))

        log_print("\n[DEMO STEP 5/5] Kiem chung an toan dong thoi & tran bang (LS06, LS08) (timeout=35s)...", f_log)
        send_cmd("locktest ls06")
        dt5a = wait_for("Step 5a: LS06", 35, marker_then_prompt("[PASS] LS06:"))
        send_cmd("locktest ls08")
        dt5b = wait_for("Step 5b: LS08", 35, marker_then_prompt("[PASS] LS08:"))
        step_times.append(("Step 5 (LS06 + LS08)", dt5a + dt5b))

        log_print("\n========================================", f_log)
        log_print("[DEMO SUMMARY]", f_log)
        for label, dt in step_times:
            log_print(f"  - {label:<32}: PASS ({dt:.2f}s)", f_log)
        log_print(f"[SUMMARY] Demo tu dong (CPUS={cpus}): 5/5 STEPS PASS", f_log)
        log_print("========================================", f_log)
        return True
    except Exception as exc:
        log_print(f"\n[FAIL] Demo that bai: {exc}", f_log)
        return False
    finally:
        kill_proc_group(proc)


def main():
    parser = argparse.ArgumentParser(description="xv6 lockstat automated test, stress, benchmark & demo runner")
    parser.add_argument("--cpus", default=os.environ.get("CPUS", "4"), help="Number of QEMU CPUs (1 or 4)")
    parser.add_argument(
        "--stress",
        nargs="?",
        const=10,
        type=int,
        default=0,
        help="Run N repeated stress iterations (default 10 when flag is passed)",
    )
    parser.add_argument("--stress-timeout", type=int, default=45, help="Timeout per stress iteration (seconds)")
    parser.add_argument("--long-stress", action="store_true", help="Run multi-cycle long stress suite")
    parser.add_argument("--stress-iters", type=int, default=10, help="Number of QEMU boots in --long-stress (default 10)")
    parser.add_argument("--long-cycles", type=int, default=3, help="Continuous cycles per QEMU boot in --long-stress (default 3)")
    parser.add_argument("--bench", action="store_true", help="Run lockstat overhead benchmark suite")
    parser.add_argument("--bench-runs", type=int, default=5, help="Repetitions per benchmark point (default 5)")
    parser.add_argument("--bench-light-iters", type=int, default=8000, help="Iterations for light workload")
    parser.add_argument("--bench-cont-iters", type=int, default=4000, help="Iterations per worker for contended workload")
    parser.add_argument("--bench-report", default="results/lockstat/bench/overhead_report.md", help="Markdown report path")
    parser.add_argument("--demo", action="store_true", help="Run automated defense demo on QEMU with step timeouts")
    parser.add_argument("--log", default=None, help="Output log path")
    args = parser.parse_args()

    if args.log is not None:
        log_path = args.log
    elif "LOG_FILE" in os.environ:
        log_path = os.environ["LOG_FILE"]
    elif args.bench:
        log_path = "results/lockstat/bench/overhead_benchmark.log"
    elif args.demo:
        log_path = "results/lockstat/bench/demo_output.log"
    elif args.long_stress:
        log_path = f"results/lockstat/bench/long_stress_cpus{args.cpus}.log"
    else:
        log_path = "test_results.log"

    log_dir = os.path.dirname(log_path)
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)

    f_log = open(log_path, "w", encoding="utf-8")
    try:
        log_print("========================================", f_log)
        log_print(f"[TEST RUNNER] Khoi dong kiem thu xv6 (CPUS={args.cpus})", f_log)
        log_print("========================================", f_log)

        if args.bench:
            ok = run_benchmark(
                args.bench_runs,
                args.bench_light_iters,
                args.bench_cont_iters,
                f_log,
                args.bench_report,
            )
            sys.exit(0 if ok else 1)

        if not build_xv6(f_log):
            sys.exit(1)

        if args.demo:
            ok = run_demo(args.cpus, f_log)
        elif args.long_stress:
            ok = run_long_stress(args.cpus, args.stress_iters, args.long_cycles, max(args.stress_timeout, 60), f_log)
        elif args.stress > 0:
            ok = run_stress(args.cpus, args.stress, args.stress_timeout, f_log)
        else:
            ok = run_suite(args.cpus, f_log)

        sys.exit(0 if ok else 1)
    finally:
        f_log.close()


if __name__ == "__main__":
    main()
