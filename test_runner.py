import argparse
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


def run_test_case(name, cmd, pass_marker, f_log, expect_panic=False, timeout=25, cpus="4"):
    log_print(
        f"[RUNNER] Dang chay '{name}' (cmd='{cmd}', expect_panic={expect_panic}, CPUS={cpus})...",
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
    cmd_sent = False
    post_cmd_idx = 0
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
                clean = output.decode("utf-8", errors="ignore").replace("$ ", "")

                if not cmd_sent and "init: starting sh" in clean:
                    time.sleep(0.15)
                    post_cmd_idx = len(clean)
                    proc.stdin.write((cmd + "\n").encode("utf-8"))
                    proc.stdin.flush()
                    cmd_sent = True

                if cmd_sent:
                    tail = clean[post_cmd_idx:]
                    if not expect_panic:
                        if "panic:" in tail or "[FAIL]" in tail:
                            elapsed = time.time() - start_time
                            log_print(
                                f"   -> [FAIL] {name}: Phat hien loi/panic som ({elapsed:.2f}s)",
                                f_log,
                            )
                            return False, clean, elapsed

                    if pass_marker in tail:
                        elapsed = time.time() - start_time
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
        tail = clean[post_cmd_idx:] if cmd_sent else clean
        if expect_panic and ("panic:" in tail or "init exiting" in tail):
            log_print(
                f"   -> [PASS] {name}: Bat duoc expected panic & tu dong reboot QEMU ({elapsed:.2f}s)",
                f_log,
            )
            return True, clean, elapsed

        log_print(f"   -> [FAIL] {name}: TIMEOUT sau {timeout}s", f_log)
        return False, clean, elapsed
    finally:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            pass
        try:
            proc.wait(timeout=2)
        except Exception:
            pass


def build_xv6(f_log):
    log_print("[TEST RUNNER] Dang bien dich xv6 fs.img...", f_log)
    res = subprocess.run(["make", "fs.img"], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if res.returncode != 0:
        log_print(f"[FAIL] Bien dich fs.img that bai:\n{res.stderr.decode('utf-8', errors='ignore')}", f_log)
        return False
    return True


def run_suite(cpus, f_log):
    cpu_flag = "--cpus=1" if str(cpus) == "1" else "--cpus=4"
    test_suite = [
        ("BOUNDARY: Syscall & Buffer Checks", "locktest boundary", "BOUNDARY_TEST: [PASS]", False, 20),
        ("LS01: Controlled Acquisitions", "locktest ls01", "[PASS] LS01:", False, 20),
        ("LS02: Uncontended Workload", "locktest ls02", "[PASS] LS02:", False, 20),
        ("LS03: Multi-core Contention", f"locktest ls03 {cpu_flag}", "[PASS] LS03:", False, 30),
        ("LS04: Metric Invariants", "locktest ls04", "[PASS] LS04:", False, 25),
        ("LS05: Duplicate Names & Unique IDs", "locktest ls05", "[PASS] LS05:", False, 25),
        ("LS06: Concurrent Snapshot Consistency", "locktest ls06", "[PASS] LS06:", False, 30),
        ("LS07: Reset & Baseline-Delta Semantics", "locktest ls07", "[PASS] LS07:", False, 30),
        ("LS08: Registry Capacity & Slot Reuse", "locktest ls08", "[PASS] LS08:", False, 30),
        ("Contention Demo", f"locktest contention {cpu_flag}", "CONTENTION_TEST: [PASS]", False, 30),
        ("CLI: lockstat", "lockstat", "FAILED_SPINS", False, 15),
        ("CLI: lockstat --sort=acquires", "lockstat --sort=acquires", "FAILED_SPINS", False, 15),
        ("CLI: lockstat info", "lockstat info", "lockstat registry:", False, 15),
        ("CLI: lockstat reset", "lockstat reset", "lockstat: counters reset to 0", False, 15),
        ("CLI: lockstat delta 1", "lockstat delta 1", "=== LOCKSTAT DELTA", False, 20),
        ("Expected-Panic Reboot Check", "echo SIMULATE_PANIC; kill 1", "panic: init exiting", True, 20),
    ]

    passed = 0
    for name, cmd, marker, exp_panic, t_out in test_suite:
        ok, log, _ = run_test_case(name, cmd, marker, f_log, exp_panic, t_out, cpus=cpus)
        if ok:
            passed += 1
        else:
            log_print("\n--- LOG LOI ---", f_log)
            log_print(log[-1500:], f_log)
            log_print("---------------\n", f_log)

    total = len(test_suite)

    # IN01 Integration Hook (kprof + lockstat)
    if detect_kprof():
        in01_cmd = "kprof start; lockstat reset; locktest contention; kprof stop; kprof show; lockstat"
        ok, log, _ = run_test_case(
            "IN01: Integration kprof + lockstat",
            in01_cmd,
            "CONTENTION_TEST: [PASS]",
            f_log,
            False,
            35,
            cpus=cpus,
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
            "[SKIP] IN01: Module kprof chua co tren nhanh/main (hook san sang trong test_runner.py)",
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


def main():
    parser = argparse.ArgumentParser(description="xv6 lockstat automated test & stress runner")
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
    parser.add_argument("--log", default=os.environ.get("LOG_FILE", "test_results.log"), help="Output log path")
    args = parser.parse_args()

    log_dir = os.path.dirname(args.log)
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)

    f_log = open(args.log, "w", encoding="utf-8")
    try:
        log_print("========================================", f_log)
        log_print(f"[TEST RUNNER] Khoi dong kiem thu xv6 (CPUS={args.cpus})", f_log)
        log_print("========================================", f_log)

        if not build_xv6(f_log):
            sys.exit(1)

        if args.stress > 0:
            ok = run_stress(args.cpus, args.stress, args.stress_timeout, f_log)
        else:
            ok = run_suite(args.cpus, f_log)

        sys.exit(0 if ok else 1)
    finally:
        f_log.close()


if __name__ == "__main__":
    main()
