#include "kernel/types.h"
#include "kernel/stat.h"
#include "user/user.h"

#define NCHILD    4
#define NITER     80
#define MAX_LOCKS 128

struct lockstat stats[MAX_LOCKS];

void
test_contention(int iters)
{
  for (int i = 0; i < NCHILD; i++) {
    int pid = fork();
    if (pid < 0) {
      printf("locktest: fork failed\n");
      exit(1);
    }
    if (pid == 0) {
      char buf[16];
      for (int j = 0; j < iters; j++) {
        // 1. Pipe lock & buffer allocation
        int p[2];
        if (pipe(p) >= 0) {
          write(p[1], "lockstat_test", 13);
          read(p[0], buf, 13);
          close(p[0]);
          close(p[1]);
        }

        // 2. kmem allocator contention via sbrk
        char *mem = sbrk(4096);
        if (mem != (char *)-1) {
          mem[0] = (char)(j & 0xff);
          sbrk(-4096);
        }
      }
      exit(0);
    }
  }

  for (int i = 0; i < NCHILD; i++) {
    wait(0);
  }
}

int
main(int argc, char *argv[])
{
  // Che do 1: Demo Contention da nhan
  if (argc >= 2 && strcmp(argv[1], "contention") == 0) {
    printf("=== BAT DAU LOCK CONTENTION DEMO ===\n");
    if (lockstat_ctl(1) != 0) {
      printf("[FAIL] lockstat_ctl reset failed\n");
      exit(1);
    }

    test_contention(100);

    int n = lockstat(stats, MAX_LOCKS);
    if (n <= 0) {
      printf("[FAIL] No locks exported\n");
      exit(1);
    }

    int total_acq = 0;
    int total_contended = 0;
    int total_failed = 0;

    printf("[DEMO] Danh sach lock co tranh chap (contended > 0):\n");
    for (int i = 0; i < n; i++) {
      total_acq += stats[i].acquisitions;
      total_contended += stats[i].contended_acquisitions;
      total_failed += stats[i].failed_attempts;

      // Invariant check
      if (stats[i].contended_acquisitions > stats[i].acquisitions) {
        printf("[FAIL] Invariant violated: contended > acq on lock %s\n",
               stats[i].name);
        exit(1);
      }

      if (stats[i].contended_acquisitions > 0) {
        printf("  - %s: acquires=%d, contended=%d, failed_spins=%d\n",
               stats[i].name, stats[i].acquisitions,
               stats[i].contended_acquisitions, stats[i].failed_attempts);
      }
    }

    printf("[DEMO] Tong hop: acquires=%d, contended=%d, failed_spins=%d\n",
           total_acq, total_contended, total_failed);

    if (total_contended > 0) {
      printf("[PASS] Contention xay ra hop le tren moi truong da CPU\n");
    } else {
      printf(
        "[INFO] Chay tren moi truong 1 CPU hoac khong co tranh chap spinlock\n");
    }

    printf("=== CONTENTION_TEST: [PASS] ===\n");
    exit(0);
  }

  // Che do 2: Test Suite day du voi cac Oracles
  printf("=== BAT DAU LOCKTEST (WITH ORACLES) ===\n");

  // Oracle 1: Kiem tra reset (LS01)
  if (lockstat_ctl(1) != 0) {
    printf("[FAIL] LS01: lockstat_ctl(RESET) failed\n");
    exit(1);
  }
  printf("[PASS] LS01: Reset counters succeeded\n");

  // Oracle 2: Kiem tra tham so loi va boundary checks (LS02)
  if (lockstat_ctl(999) != -1) {
    printf("[FAIL] LS02: Invalid ctl command did not return -1\n");
    exit(1);
  }
  if (lockstat((void *)0, MAX_LOCKS) != -1) {
    printf("[FAIL] LS02: Null address was not rejected\n");
    exit(1);
  }
  if (lockstat(stats, -1) != -1) {
    printf("[FAIL] LS02: Negative capacity was not rejected\n");
    exit(1);
  }
  printf(
    "[PASS] LS02: Invalid ctl command and boundary checks properly rejected\n");

  // Oracle 3: Tao tranh chap va kiem chung metrics (LS03)
  if (lockstat_ctl(1) != 0) {
    printf("[FAIL] LS03: Pre-reset failed\n");
    exit(1);
  }

  test_contention(NITER);

  int n = lockstat(stats, MAX_LOCKS);
  if (n <= 0) {
    printf("[FAIL] LS03: No locks exported\n");
    exit(1);
  }

  int total_acq = 0;
  int total_contended = 0;
  int total_failed = 0;

  for (int i = 0; i < n; i++) {
    total_acq += stats[i].acquisitions;
    total_contended += stats[i].contended_acquisitions;
    total_failed += stats[i].failed_attempts;

    // Oracle 4: Invariant check (LS04)
    if (stats[i].contended_acquisitions > stats[i].acquisitions) {
      printf("[FAIL] LS04: contended (%d) > acquisitions (%d) for lock %s\n",
             stats[i].contended_acquisitions, stats[i].acquisitions,
             stats[i].name);
      exit(1);
    }
    if (stats[i].contended_acquisitions > 0 &&
        stats[i].failed_attempts < stats[i].contended_acquisitions) {
      printf("[FAIL] LS04: failed_attempts (%d) < contended (%d) for lock %s\n",
             stats[i].failed_attempts, stats[i].contended_acquisitions,
             stats[i].name);
      exit(1);
    }
  }

  if (total_acq <= 0) {
    printf("[FAIL] LS03: total_acq == 0\n");
    exit(1);
  }

  printf(
    "[PASS] LS03: Exported %d locks (total_acq=%d, contended=%d, failed=%d)\n",
    n, total_acq, total_contended, total_failed);
  printf(
    "[PASS] LS04: Invariants hold (contended <= acq and failed >= contended)\n");

  printf("=== LOCKTEST: [PASS] ===\n");
  exit(0);
}
