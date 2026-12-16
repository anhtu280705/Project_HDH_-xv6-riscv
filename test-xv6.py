#!/usr/bin/env python3

#
# python script that tests xv6 without having to boot it and type to its shell
#
# ./test-xv6.py usertests  (runs usertests)
# ./test-xv6.py -q usertests (runs the quick tests of usertests)
# ./test-xv6.py crash  (runs the crash tests)
# ./test-xv6.py log (runs the log crash test)

import argparse, os, inspect, re, signal, subprocess, sys, time
from subprocess import run

sys.stdout.reconfigure(line_buffering=True)

parser = argparse.ArgumentParser()
parser.add_argument('testrex', help="test name or regular expression")
parser.add_argument("-q", action='store_true', help="usertests quick")
args = parser.parse_args()

class BootTimeoutError(Exception):
    pass

class QemuExitedError(Exception):
    pass

class QEMU(object):

    def __init__(self, reset=False):
        if reset:
            self.build_xv6()
            self.reset_fs()
        q = ["make", "qemu"]
        self.proc = subprocess.Popen(q, stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT)
        os.set_blocking(self.proc.stdout.fileno(), False)
        self.output = ""
        self.outbytes = bytearray()
        self.reported = 0
        self.eof = False
        time.sleep(0.1)

    def reset_fs(self):
        try:
            run(["rm", "-f", "fs.img"], check=True)
            run(["make", "fs.img"], check=True)
        except subprocess.CalledProcessError as e:
            print(f"Command failed with exit code {e.returncode}")

    def build_xv6(self):
        try:
            run(["make", "kernel/kernel"], check=True)
        except subprocess.CalledProcessError as e:
            print(f"Command failed with exit code {e.returncode}")

    def save_output(self, output=None):
      data = self.output if output is None else output
      try:
        with open("test-xv6.out", "w") as f:
            f.write(data)
            f.close()
      except OSError as e:
        print("Provided a bad results path. Error:", e)     
        
    def cmd(self, c):
        if isinstance(c, str):
            c = c.encode('utf-8')
        self.proc.stdin.write(c)
        self.proc.stdin.flush()

    def _find_qemu_pids(self):
        ps = run(['ps', '-eo', 'pid,ppid,comm', '--no-headers'],
                 stdout=subprocess.PIPE, encoding='utf8')
        children = {}
        comms = {}
        for line in ps.stdout.splitlines():
            parts = line.split(None, 2)
            if len(parts) < 3:
                continue
            pid, ppid, comm = int(parts[0]), int(parts[1]), parts[2].strip()
            children.setdefault(ppid, []).append(pid)
            comms[pid] = comm
        descendants = []
        queue = [self.proc.pid]
        while queue:
            cur = queue.pop(0)
            for child in children.get(cur, []):
                descendants.append((child, comms.get(child, "")))
                queue.append(child)
        qemu_pids = [pid for pid, comm in descendants if "qemu" in comm]
        return qemu_pids, descendants

    def crash(self):
        self.read()
        qemu_pids, descendants = self._find_qemu_pids()
        if len(qemu_pids) == 0:
            print(f"no qemu (rc={self.proc.poll()}, descendants={descendants})")
            self.save_output()
            self.stop()
            sys.exit(1)
        for pid in qemu_pids:
            print("kill", pid)
            os.kill(pid, signal.SIGKILL)
        # Wait for make and qemu to fully exit so fs.img lock is released.
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()

    def wait_prompt(self, timeout=30, raise_on_timeout=False):
        t0 = time.time()
        deadline = t0 + timeout
        while True:
            self.read()
            if any(re.match(r'^panic:', line) for line in self.lines()):
                self.error('^panic:')
            if "init: starting sh" in self.output and "$ " in self.output:
                return time.time() - t0
            if self.eof:
                if raise_on_timeout:
                    self.save_output()
                    raise QemuExitedError(f"rc={self.proc.poll()}")
                self.error('^\\$ ')
            if time.time() >= deadline:
                if raise_on_timeout:
                    self.save_output()
                    raise BootTimeoutError(f"{time.time() - t0:.2f}s")
                self.error('^\\$ ')
            time.sleep(0.02)

    def read(self):
        while True:
            try:
                buf = os.read(self.proc.stdout.fileno(), 4096)
            except BlockingIOError:
                break
            if len(buf) == 0:  # qemu exited
                if self.proc.poll() is not None:
                    self.eof = True
                break
            self.outbytes.extend(buf)
        self.output = self.outbytes.decode("utf-8", "replace")

    def lines(self):
        return self.output.splitlines()

    def error(self, *regexps):
        print("FAIL: match failed", regexps)
        self.save_output()
        self.stop()
        sys.exit(1)

    def match(self, *regexps, exit=True):
        found = False
        for line in self.lines():
            if any(re.match(r, line) for r in regexps):
                print(line)
                found = True
        if not found and exit:
            self.error(*regexps)
        return found

    # Print the lines matching regexp that have arrived since the last
    # call.  A trailing partial line is left for the next call, so that
    # each line is printed once, after all of it has been read.
    def progress(self, regexp):
        end = self.output.rfind("\n") + 1
        if end <= self.reported:
            return
        for line in self.output[self.reported:end].splitlines():
            if re.match(regexp, line):
                print(line)
        self.reported = end

    def monitor(self, *regexps, progress="", timeout):
        deadline = time.time() + timeout
        while True:
            time.sleep(1)
            timeleft = deadline - time.time()
            if timeleft < 0:
                self.error(*regexps)
            self.read()
            if progress:
                self.progress(progress)
            if self.match(*regexps, exit=False):
                return

def crash_log(delay):
    q = QEMU(True)
    try:
        boot_t = q.wait_prompt(timeout=30, raise_on_timeout=True)
    except BootTimeoutError:
        out = q.output
        q.stop()
        return "boot_timeout", {"phase": "crash_boot", "output": out}
    except QemuExitedError as e:
        out = q.output
        q.stop()
        return "qemu_exited", {"phase": "crash_boot", "detail": str(e), "output": out}

    cmd_start = len(q.output)
    t0 = time.time()
    q.cmd("logstress f0 f1 f2 f3 f4 f5\n")
    deadline = t0 + delay
    while True:
        q.read()
        if any(re.match(r'^panic:', line) for line in q.lines()):
            q.error('^panic:')
        run_out = q.output[cmd_start:]
        if "$ " in run_out:
            elapsed = time.time() - t0
            out = q.output
            q.stop()
            return "finished_early", {"elapsed": elapsed, "boot": boot_t, "output": out}
        if q.eof:
            rc = q.proc.poll()
            out = q.output
            q.stop()
            return "qemu_exited", {"phase": "logstress", "detail": f"rc={rc}", "output": out}
        if time.time() >= deadline:
            break
        time.sleep(0.02)

    q.crash()
    out = q.output
    q.stop()
    return "crashed", {"boot": boot_t, "output": out}

def recover_log():
    q = QEMU()
    t0 = time.time()
    deadline = t0 + 30
    saw_recovering = False
    while True:
        q.read()
        if any(re.match(r'^panic:', line) for line in q.lines()):
            q.error('^panic:')
        if q.match('^recovering', exit=False):
            saw_recovering = True
            break
        if "init: starting sh" in q.output and "$ " in q.output:
            rec_boot = time.time() - t0
            out = q.output
            q.stop()
            return False, "no_recovering", {"rec_boot": rec_boot, "output": out}
        if q.eof:
            rc = q.proc.poll()
            out = q.output
            q.stop()
            return False, f"qemu_exited(phase=recover_boot, rc={rc})", {"output": out}
        if time.time() >= deadline:
            out = q.output
            q.save_output()
            q.stop()
            return False, "boot_timeout", {"phase": "recover_boot", "output": out}
        time.sleep(0.02)

    if saw_recovering:
        try:
            q.wait_prompt(timeout=30, raise_on_timeout=True)
        except BootTimeoutError:
            out = q.output
            q.stop()
            return False, "boot_timeout", {"phase": "recover_prompt", "output": out}
        except QemuExitedError as e:
            out = q.output
            q.stop()
            return False, f"qemu_exited(phase=recover_prompt, {e})", {"output": out}

        ls_start = len(q.output)
        q.cmd("ls\n")
        ls_deadline = time.time() + 30
        while True:
            q.read()
            if any(re.match(r'^panic:', line) for line in q.lines()):
                q.error('^panic:')
            ls_out = q.output[ls_start:]
            done_ls = "$ " in ls_out
            end = ls_out.rfind("\n") + 1
            if done_ls or end > 0:
                scan_text = ls_out if done_ls else ls_out[:end]
                for line in scan_text.splitlines():
                    if re.match(r'^f5\b', line):
                        print(line)
                        out = q.output
                        q.stop()
                        return True, "ok", {"output": out}
            if done_ls:
                out = q.output
                q.stop()
                return False, "no_f5_after_recover", {"output": out}
            if q.eof:
                rc = q.proc.poll()
                out = q.output
                q.stop()
                return False, f"qemu_exited(phase=recover_ls, rc={rc})", {"output": out}
            if time.time() >= ls_deadline:
                q.error('f5')
            time.sleep(0.02)

    q.stop()
    return False, "no_recovering", {"rec_boot": time.time() - t0, "output": q.output}

def forphan():
    q = QEMU(True)
    q.wait_prompt(timeout=30)
    q.cmd("forphan\n")
    q.monitor('wait', timeout=30)
    q.crash()
    q.stop()

def dorphan():
    q = QEMU(True)
    q.wait_prompt(timeout=30)
    q.cmd("dorphan\n")
    q.monitor('wait', timeout=30)
    q.crash()
    q.stop()

def recover_orphan():
    q = QEMU()
    q.monitor('^ireclaim', timeout=30)
    q.stop()

def test_log():
    print("Test recovery of log")
    initial_delays = [0.8, 1.5, 2.5, 3.5, 5.0, 7.0, 9.0]
    ratios = [0.50, 0.35, 0.65, 0.25, 0.75, 0.42, 0.58, 0.20, 0.80]
    known_elapsed = None
    min_delay = 0.0
    init_idx = 0
    ratio_idx = 0
    consecutive_boot_timeouts = 0
    last_output = ""

    for i in range(30):
        if known_elapsed is not None:
            low = 0.20 * known_elapsed
            high = 0.80 * known_elapsed
            if min_delay > 0:
                low = max(low, min(min_delay, 0.75 * known_elapsed))
                if low > high:
                    high = low
            r = ratios[ratio_idx % len(ratios)]
            ratio_idx += 1
            u = (r - 0.20) / 0.60
            delay = low + u * (high - low)
            delay = max(0.05, min(delay, 0.85 * known_elapsed))
        else:
            candidates = [d for d in initial_delays if d >= min_delay]
            if not candidates:
                delay = min_delay
            elif init_idx < len(initial_delays):
                while init_idx < len(initial_delays) and initial_delays[init_idx] < min_delay:
                    init_idx += 1
                if init_idx < len(initial_delays):
                    delay = initial_delays[init_idx]
                    init_idx += 1
                else:
                    delay = candidates[ratio_idx % len(candidates)]
                    ratio_idx += 1
            else:
                wrap_pool = [d for d in initial_delays if d >= max(1.5, min_delay)] or candidates
                delay = wrap_pool[ratio_idx % len(wrap_pool)]
                ratio_idx += 1

        status, info = crash_log(delay)
        if status == "finished_early":
            elapsed = info["elapsed"]
            known_elapsed = elapsed if known_elapsed is None else min(known_elapsed, elapsed)
            consecutive_boot_timeouts = 0
            last_output = info.get("output", "")
            print(f"log attempt {i + 1}: delay={delay:.2f}s -> finished_early(t={elapsed:.2f}s)")
            continue
        if status in ("boot_timeout", "qemu_exited"):
            last_output = info.get("output", "")
            if status == "boot_timeout":
                consecutive_boot_timeouts += 1
                summary = f"boot_timeout(phase={info['phase']})"
            else:
                consecutive_boot_timeouts = 0
                summary = f"qemu_exited(phase={info['phase']}, {info['detail']})"
            print(f"log attempt {i + 1}: delay={delay:.2f}s -> {summary}")
            if consecutive_boot_timeouts >= 3:
                break
            continue

        consecutive_boot_timeouts = 0
        ok, reason, rec_info = recover_log()
        if ok:
            print("OK")
            return
        last_output = rec_info.get("output", "")
        if reason == "no_f5_after_recover":
            min_delay = max(min_delay, delay * 1.25)
            summary = "no_f5_after_recover"
        elif reason == "no_recovering":
            summary = f"no_recovering(boot={info['boot']:.2f}s, rec_boot={rec_info['rec_boot']:.2f}s)"
        elif reason == "boot_timeout":
            consecutive_boot_timeouts += 1
            summary = f"boot_timeout(phase={rec_info['phase']})"
        else:
            summary = reason
        print(f"log attempt {i + 1}: delay={delay:.2f}s -> {summary}")
        if consecutive_boot_timeouts >= 3:
            break

    if last_output:
        try:
            with open("test-xv6.out", "w") as f:
                f.write(last_output)
        except OSError:
            pass
    print("FAIL")
    sys.exit(1)
    
def test_forphan():
    print("Test recovery of an orphaned file")
    forphan()
    recover_orphan()
    print("OK")

def test_dorphan():
    print("Test recovery of an orphaned file")
    dorphan()
    recover_orphan()
    print("OK")

def test_crash():
    test_log()
    test_forphan()
    test_dorphan()

def test_usertests(test=""):
    timeout = 600
    opt = ""
    if args.q:
        opt = " -q"
        timeout = 300
    elif test != "":
        opt += " " + test
    q = QEMU(True)
    q.wait_prompt(timeout=30)
    q.cmd("usertests" + opt + "\n")
    q.monitor('^ALL TESTS PASSED', progress='test', timeout=timeout)
    q.stop()

def main():
    print(args)
    rex = r'%s' % args.testrex
    funcs = [(obj,name) for name,obj in inspect.getmembers(sys.modules[__name__]) 
                     if (inspect.isfunction(obj) and 
                         name.startswith('test'))]
    none = True
    for (f,n) in funcs:
        if re.search(rex, n):
            none = False
            f()
    if none:
        test_usertests(test=args.testrex)

main()
