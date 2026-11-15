import subprocess
import time
import sys
import select
import os
import signal

LOG_FILE = os.environ.get("LOG_FILE", "test_results.log")

def log_print(msg, f_log):
    print(msg)
    if f_log:
        f_log.write(msg + "\n")
        f_log.flush()

def run_test_case(name, cmd, pass_marker, f_log, expect_panic=False, timeout=25, cpus="4"):
    log_print(f"[RUNNER] Dang chay '{name}' (cmd='{cmd}', expect_panic={expect_panic}, CPUS={cpus})...", f_log)
    make_cmd = ["make", "qemu", f"CPUS={cpus}"]
    proc = subprocess.Popen(
        make_cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        preexec_fn=os.setsid
    )
    output = b""
    cmd_sent = False
    start_time = time.time()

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
                    time.sleep(0.2)
                    proc.stdin.write((cmd + "\n").encode("utf-8"))
                    proc.stdin.flush()
                    cmd_sent = True

                if cmd_sent and pass_marker in clean:
                    if expect_panic:
                        log_print(f"   -> [PASS] {name}: Bat duoc expected panic & tu dong reboot QEMU", f_log)
                    else:
                        log_print(f"   -> [PASS] {name}", f_log)
                    return True, clean

        clean = output.decode("utf-8", errors="ignore").replace("$ ", "")
        if expect_panic and ("panic:" in clean or "init exiting" in clean):
            log_print(f"   -> [PASS] {name}: Bat duoc expected panic & tu dong reboot QEMU", f_log)
            return True, clean

        log_print(f"   -> [FAIL] {name}: TIMEOUT sau {timeout}s", f_log)
        return False, clean
    finally:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            pass

def main():
    cpus = os.environ.get("CPUS", "4")
    f_log = open(LOG_FILE, "w", encoding="utf-8")

    log_print("========================================", f_log)
    log_print(f"[TEST RUNNER] Khoi dong kiem thu xv6 (CPUS={cpus})", f_log)
    log_print("========================================", f_log)
    log_print("[TEST RUNNER] Dang bien dich xv6 fs.img...", f_log)

    res = subprocess.run(["make", "fs.img"], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if res.returncode != 0:
        log_print(f"[FAIL] Bien dich fs.img that bai:\n{res.stderr.decode('utf-8')}", f_log)
        f_log.close()
        sys.exit(1)

    test_suite = [
        ("Lockstat Oracles & Invariants", "locktest", "LOCKTEST: [PASS]", False, 25),
        ("Lockstat Contention Demo", "locktest contention", "CONTENTION_TEST: [PASS]", False, 25),
        ("Lockstat CLI Sort", "lockstat", "LOCK", False, 15),
        ("Lockstat CLI Reset", "lockstat reset", "reset", False, 15),
        ("Lockstat CLI Delta", "lockstat delta 1", "LOCK", False, 15),
        ("Expected-Panic Reboot Check", "echo SIMULATE_PANIC; kill 1", "panic: init exiting", True, 20),
    ]

    passed = 0
    for name, cmd, marker, exp_panic, t_out in test_suite:
        ok, log = run_test_case(name, cmd, marker, f_log, exp_panic, t_out, cpus=cpus)
        if ok:
            passed += 1
        else:
            log_print("\n--- LOG LOI ---", f_log)
            log_print(log[-1500:], f_log)
            log_print("---------------\n", f_log)

    log_print("========================================", f_log)
    log_print(f"[SUMMARY] Ket qua kiem thu (CPUS={cpus}): {passed}/{len(test_suite)} PASS", f_log)
    log_print("========================================", f_log)

    f_log.close()
    sys.exit(0 if passed == len(test_suite) else 1)

if __name__ == "__main__":
    main()
