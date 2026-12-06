#include "kernel/types.h"
#include "kernel/stat.h"
#include "kernel/fcntl.h"
#include "user/user.h"

#define MAX_LOCKS 256

static struct lockstat g_s0[MAX_LOCKS];
static struct lockstat g_s1[MAX_LOCKS];
static struct lockstat g_s2[MAX_LOCKS];
static struct lockstat g_s3[MAX_LOCKS];

static int
has_id(struct lockstat *arr, int n, uint id)
{
  for (int i = 0; i < n; i++) {
    if (arr[i].id == id)
      return i;
  }
  return -1;
}

static int
find_new_pipe(struct lockstat *before, int nb, struct lockstat *after, int na,
              struct lockstat *out)
{
  int found = 0;
  for (int i = 0; i < na; i++) {
    if (strcmp(after[i].name, "pipe") == 0 &&
        has_id(before, nb, after[i].id) < 0) {
      if (out && found == 0)
        *out = after[i];
      found++;
    }
  }
  return found;
}

static void
verify_snapshot(struct lockstat *arr, int n, char *tag)
{
  if (n < 0 || n > MAX_LOCKS) {
    printf("[FAIL] %s: invalid snapshot count %d\n", tag, n);
    exit(1);
  }
  for (int i = 0; i < n; i++) {
    if (arr[i].id == 0) {
      printf("[FAIL] %s: entry %d has id == 0 (%s)\n", tag, i, arr[i].name);
      exit(1);
    }
    int has_nul = 0;
    for (int k = 0; k < (int)sizeof(arr[i].name); k++) {
      if (arr[i].name[k] == '\0') {
        has_nul = 1;
        break;
      }
    }
    if (!has_nul || arr[i].name[0] == '\0') {
      printf("[FAIL] %s: entry %d invalid lock name\n", tag, i);
      exit(1);
    }
    if (arr[i].contended_acquisitions > arr[i].acquisitions) {
      printf("[FAIL] %s: contended (%d) > acq (%d) on %s (id=%d)\n", tag,
             arr[i].contended_acquisitions, arr[i].acquisitions, arr[i].name,
             arr[i].id);
      exit(1);
    }
    if (arr[i].failed_attempts < arr[i].contended_acquisitions) {
      printf("[FAIL] %s: failed (%d) < contended (%d) on %s (id=%d)\n", tag,
             arr[i].failed_attempts, arr[i].contended_acquisitions, arr[i].name,
             arr[i].id);
      exit(1);
    }
    for (int j = i + 1; j < n; j++) {
      if (arr[i].id == arr[j].id) {
        printf("[FAIL] %s: duplicate lock id %d (%s / %s)\n", tag, arr[i].id,
               arr[i].name, arr[j].name);
        exit(1);
      }
    }
  }
}

static void
run_contention_workload(int nchild, int iters)
{
  int shared_p[2];
  if (pipe(shared_p) < 0) {
    printf("[FAIL] pipe failed in contention workload\n");
    exit(1);
  }

  for (int k = 0; k < 32; k++) {
    if (write(shared_p[1], "x", 1) != 1) {
      printf("[FAIL] preload shared pipe failed\n");
      exit(1);
    }
  }

  for (int i = 0; i < nchild; i++) {
    int pid = fork();
    if (pid < 0) {
      printf("[FAIL] fork failed in contention workload\n");
      exit(1);
    }
    if (pid == 0) {
      char ch;
      for (int j = 0; j < iters; j++) {
        if (read(shared_p[0], &ch, 1) == 1)
          write(shared_p[1], &ch, 1);

        char *mem = sbrk(4096);
        if (mem != (char *)-1) {
          mem[0] = (char)(j & 0xff);
          sbrk(-4096);
        }

        uptime();

        if ((j & 7) == 0) {
          int lp[2];
          if (pipe(lp) >= 0) {
            write(lp[1], "c", 1);
            read(lp[0], &ch, 1);
            close(lp[0]);
            close(lp[1]);
          }
        }
      }
      exit(0);
    }
  }

  for (int i = 0; i < nchild; i++) {
    int st = 0;
    if (wait(&st) < 0 || st != 0) {
      printf("[FAIL] child exited abnormally in contention workload\n");
      exit(1);
    }
  }
  close(shared_p[0]);
  close(shared_p[1]);
}

static void
run_boundary_checks(void)
{
  if (lockstat_ctl(999) != -1) {
    printf("[FAIL] BOUNDARY: invalid ctl cmd 999 did not return -1\n");
    exit(1);
  }
  if (lockstat_ctl(-1) != -1) {
    printf("[FAIL] BOUNDARY: invalid ctl cmd -1 did not return -1\n");
    exit(1);
  }
  if (lockstat((void *)0, MAX_LOCKS) != -1) {
    printf("[FAIL] BOUNDARY: null user buffer did not return -1\n");
    exit(1);
  }
  if (lockstat(g_s0, -1) != -1) {
    printf("[FAIL] BOUNDARY: negative max did not return -1\n");
    exit(1);
  }
  if (lockstat(g_s0, 0) != 0) {
    printf("[FAIL] BOUNDARY: max=0 did not return 0\n");
    exit(1);
  }
  if (lockstat_ctl(LOCKSTAT_CTL_STATUS) != 1 ||
      lockstat_ctl(LOCKSTAT_CTL_DISABLE) != 0 ||
      lockstat_ctl(LOCKSTAT_CTL_STATUS) != 0 ||
      lockstat_ctl(LOCKSTAT_CTL_ENABLE) != 0 ||
      lockstat_ctl(LOCKSTAT_CTL_STATUS) != 1) {
    printf("[FAIL] BOUNDARY: lockstat enable/disable/status toggle failed\n");
    exit(1);
  }
  printf("[PASS] BOUNDARY: Invalid ctl commands and user buffer checks pass\n");
}

// LS01: Exact N acquisitions on a controlled pipe lock give delta == N.
static void
run_ls01(void)
{
  int p[2];
  if (pipe(p) < 0) {
    printf("[FAIL] LS01: pipe failed\n");
    exit(1);
  }

  int n0 = lockstat(g_s0, MAX_LOCKS);
  verify_snapshot(g_s0, n0, "LS01-before");

  const int n_write = 30;
  const int n_read = 30;
  const int expected = n_write + n_read;
  char ch = 'a';

  for (int i = 0; i < n_write; i++) {
    if (write(p[1], &ch, 1) != 1) {
      printf("[FAIL] LS01: write failed\n");
      exit(1);
    }
  }
  for (int i = 0; i < n_read; i++) {
    if (read(p[0], &ch, 1) != 1) {
      printf("[FAIL] LS01: read failed\n");
      exit(1);
    }
  }

  int n1 = lockstat(g_s1, MAX_LOCKS);
  verify_snapshot(g_s1, n1, "LS01-after");

  struct lockstat rec;
  int found = find_new_pipe(g_s0, n0, g_s1, n1, &rec);
  close(p[0]);
  close(p[1]);

  if (found != 1) {
    printf("[FAIL] LS01: expected 1 new pipe lock, got %d\n", found);
    exit(1);
  }
  if (rec.acquisitions != expected) {
    printf("[FAIL] LS01: expected acquisitions=%d, got %d\n", expected,
           rec.acquisitions);
    exit(1);
  }
  printf("[PASS] LS01: Controlled pipe lock delta acquisitions == %d (id=%d)\n",
         rec.acquisitions, rec.id);
}

// LS02: Uncontended single-owner pipe workload has 0 contention and 0 fails.
static void
run_ls02(void)
{
  int p[2];
  if (pipe(p) < 0) {
    printf("[FAIL] LS02: pipe failed\n");
    exit(1);
  }

  int n0 = lockstat(g_s0, MAX_LOCKS);
  verify_snapshot(g_s0, n0, "LS02-before");

  const int rounds = 100;
  char ch = 'u';
  for (int i = 0; i < rounds; i++) {
    if (write(p[1], &ch, 1) != 1 || read(p[0], &ch, 1) != 1) {
      printf("[FAIL] LS02: pipe IO failed\n");
      exit(1);
    }
  }

  int n1 = lockstat(g_s1, MAX_LOCKS);
  verify_snapshot(g_s1, n1, "LS02-after");

  struct lockstat rec;
  int found = find_new_pipe(g_s0, n0, g_s1, n1, &rec);
  close(p[0]);
  close(p[1]);

  if (found != 1) {
    printf("[FAIL] LS02: expected 1 new pipe lock, got %d\n", found);
    exit(1);
  }
  if (rec.acquisitions != (uint)(rounds * 2)) {
    printf("[FAIL] LS02: expected acq=%d, got %d\n", rounds * 2,
           rec.acquisitions);
    exit(1);
  }
  if (rec.contended_acquisitions != 0 || rec.failed_attempts != 0) {
    printf("[FAIL] LS02: unexpected contention (contended=%d, failed=%d)\n",
           rec.contended_acquisitions, rec.failed_attempts);
    exit(1);
  }
  printf(
    "[PASS] LS02: Uncontended workload acq=%d, contended=0, failed=0 (id=%d)\n",
    rec.acquisitions, rec.id);
}

// LS03: Multi-core contention on CPUS=4 creates contended > 0 and failed > 0.
static void
run_ls03(int expect_contention)
{
  if (lockstat_ctl(LOCKSTAT_CTL_RESET) != 0) {
    printf("[FAIL] LS03: reset failed\n");
    exit(1);
  }

  run_contention_workload(4, 200);

  int n = lockstat(g_s0, MAX_LOCKS);
  verify_snapshot(g_s0, n, "LS03");
  if (n <= 0) {
    printf("[FAIL] LS03: no locks exported\n");
    exit(1);
  }

  uint total_acq = 0;
  uint total_cont = 0;
  uint total_fail = 0;
  for (int i = 0; i < n; i++) {
    total_acq += g_s0[i].acquisitions;
    total_cont += g_s0[i].contended_acquisitions;
    total_fail += g_s0[i].failed_attempts;
  }

  if (total_acq == 0) {
    printf("[FAIL] LS03: total_acq == 0\n");
    exit(1);
  }
  if (expect_contention && (total_cont == 0 || total_fail == 0)) {
    printf("[FAIL] LS03: expected contention on multi-CPU, got "
           "contended=%d failed=%d\n",
           total_cont, total_fail);
    exit(1);
  }

  printf("[PASS] LS03: Contention workload acq=%d, contended=%d, failed=%d "
         "(strict=%d)\n",
         total_acq, total_cont, total_fail, expect_contention);
}

// LS04: Metric invariants across entire snapshot under mixed workload.
static void
run_ls04(void)
{
  run_contention_workload(4, 80);

  int n = lockstat(g_s0, MAX_LOCKS);
  if (n <= 0) {
    printf("[FAIL] LS04: empty snapshot\n");
    exit(1);
  }
  verify_snapshot(g_s0, n, "LS04");
  printf("[PASS] LS04: All %d exported locks satisfy invariants\n", n);
}

// LS05: Duplicate lock names ("pipe", "proc", "sleep lock") retain unique IDs.
static void
run_ls05(void)
{
  // Fork two brief children so multiple "proc" locks record acquisitions.
  for (int c = 0; c < 2; c++) {
    int pid = fork();
    if (pid < 0) {
      printf("[FAIL] LS05: fork failed\n");
      exit(1);
    }
    if (pid == 0)
      exit(0);
    wait(0);
  }

  int p1[2], p2[2];
  if (pipe(p1) < 0 || pipe(p2) < 0) {
    printf("[FAIL] LS05: pipe failed\n");
    exit(1);
  }

  int n0 = lockstat(g_s0, MAX_LOCKS);
  verify_snapshot(g_s0, n0, "LS05-before");

  for (int i = 0; i < 15; i++) {
    if (write(p1[1], "1", 1) != 1) {
      printf("[FAIL] LS05: write p1 failed\n");
      exit(1);
    }
  }
  for (int i = 0; i < 45; i++) {
    if (write(p2[1], "2", 1) != 1) {
      printf("[FAIL] LS05: write p2 failed\n");
      exit(1);
    }
  }

  int n1 = lockstat(g_s1, MAX_LOCKS);
  verify_snapshot(g_s1, n1, "LS05-after");

  int pipe_cnt = 0;
  uint pipe_ids[4];
  uint pipe_acqs[4];
  for (int i = 0; i < n1; i++) {
    if (strcmp(g_s1[i].name, "pipe") == 0 && has_id(g_s0, n0, g_s1[i].id) < 0) {
      if (pipe_cnt < 4) {
        pipe_ids[pipe_cnt] = g_s1[i].id;
        pipe_acqs[pipe_cnt] = g_s1[i].acquisitions;
      }
      pipe_cnt++;
    }
  }

  close(p1[0]);
  close(p1[1]);
  close(p2[0]);
  close(p2[1]);

  if (pipe_cnt != 2) {
    printf("[FAIL] LS05: expected 2 new pipe entries, got %d\n", pipe_cnt);
    exit(1);
  }
  if (pipe_ids[0] == pipe_ids[1]) {
    printf("[FAIL] LS05: duplicate pipes share same id %d\n", pipe_ids[0]);
    exit(1);
  }
  int saw15 = (pipe_acqs[0] == 15 || pipe_acqs[1] == 15);
  int saw45 = (pipe_acqs[0] == 45 || pipe_acqs[1] == 45);
  if (!saw15 || !saw45) {
    printf("[FAIL] LS05: pipe counters mixed up (%d, %d)\n", pipe_acqs[0],
           pipe_acqs[1]);
    exit(1);
  }

  int proc_cnt = 0;
  for (int i = 0; i < n1; i++) {
    if (strcmp(g_s1[i].name, "proc") == 0)
      proc_cnt++;
  }
  if (proc_cnt < 2) {
    printf("[FAIL] LS05: expected >=2 distinct proc locks, got %d\n", proc_cnt);
    exit(1);
  }

  printf("[PASS] LS05: Duplicate names separated by ID (pipe ids %d/%d, "
         "proc_locks=%d)\n",
         pipe_ids[0], pipe_ids[1], proc_cnt);
}

// LS06: Concurrent snapshot reads while multi-CPU writers update locks.
static void
run_ls06(void)
{
  const int nwriters = 3;
  int ready_p[2], done_p[2];
  if (pipe(ready_p) < 0 || pipe(done_p) < 0) {
    printf("[FAIL] LS06: pipe failed\n");
    exit(1);
  }

  for (int w = 0; w < nwriters; w++) {
    int pid = fork();
    if (pid < 0) {
      printf("[FAIL] LS06: fork failed\n");
      exit(1);
    }
    if (pid == 0) {
      close(ready_p[0]);
      close(done_p[0]);
      write(ready_p[1], "r", 1);
      for (int j = 0; j < 200; j++) {
        char *m = sbrk(4096);
        if (m != (char *)-1) {
          m[0] = (char)j;
          sbrk(-4096);
        }
        int lp[2];
        if (pipe(lp) >= 0) {
          char c = 's';
          write(lp[1], &c, 1);
          read(lp[0], &c, 1);
          close(lp[0]);
          close(lp[1]);
        }
      }
      write(done_p[1], "d", 1);
      close(ready_p[1]);
      close(done_p[1]);
      exit(0);
    }
  }

  close(ready_p[1]);
  close(done_p[1]);

  char sig;
  for (int w = 0; w < nwriters; w++) {
    if (read(ready_p[0], &sig, 1) != 1) {
      printf("[FAIL] LS06: ready sync failed\n");
      exit(1);
    }
  }

  int snaps = 0;
  for (int iter = 0; iter < 150; iter++) {
    int n = lockstat(g_s0, MAX_LOCKS);
    verify_snapshot(g_s0, n, "LS06");
    snaps++;
  }

  for (int w = 0; w < nwriters; w++) {
    if (read(done_p[0], &sig, 1) != 1) {
      printf("[FAIL] LS06: done sync failed\n");
      exit(1);
    }
  }
  close(ready_p[0]);
  close(done_p[0]);

  for (int w = 0; w < nwriters; w++) {
    int st = 0;
    if (wait(&st) < 0 || st != 0) {
      printf("[FAIL] LS06: writer exited with error\n");
      exit(1);
    }
  }

  printf("[PASS] LS06: %d concurrent snapshots verified with 0 corruptions\n",
         snaps);
}

// LS07: Baseline-delta and reset semantics (including background & concurrent).
static void
run_ls07(void)
{
  int p[2];
  if (pipe(p) < 0) {
    printf("[FAIL] LS07: pipe failed\n");
    exit(1);
  }

  int n0 = lockstat(g_s0, MAX_LOCKS);
  verify_snapshot(g_s0, n0, "LS07-init");

  for (int i = 0; i < 10; i++) {
    if (write(p[1], "a", 1) != 1) {
      printf("[FAIL] LS07: initial write failed\n");
      exit(1);
    }
  }

  int n1 = lockstat(g_s1, MAX_LOCKS);
  verify_snapshot(g_s1, n1, "LS07-s1");

  struct lockstat rec;
  if (find_new_pipe(g_s0, n0, g_s1, n1, &rec) != 1 || rec.acquisitions != 10) {
    printf("[FAIL] LS07: failed to isolate controlled pipe (acq=%d)\n",
           rec.acquisitions);
    exit(1);
  }
  uint target_id = rec.id;

  // Background activity while updating controlled pipe for delta test.
  int bg_pid = fork();
  if (bg_pid < 0) {
    printf("[FAIL] LS07: fork bg failed\n");
    exit(1);
  }
  if (bg_pid == 0) {
    for (int i = 0; i < 60; i++) {
      char *m = sbrk(4096);
      if (m != (char *)-1) {
        m[0] = (char)i;
        sbrk(-4096);
      }
    }
    pause(1);
    exit(0);
  }

  for (int i = 0; i < 25; i++) {
    if (write(p[1], "b", 1) != 1) {
      printf("[FAIL] LS07: delta write failed\n");
      exit(1);
    }
  }
  wait(0);

  int n2 = lockstat(g_s2, MAX_LOCKS);
  verify_snapshot(g_s2, n2, "LS07-s2");

  int idx2 = has_id(g_s2, n2, target_id);
  if (idx2 < 0) {
    printf("[FAIL] LS07: target pipe missing in s2\n");
    exit(1);
  }
  if (g_s2[idx2].acquisitions != 35) {
    printf("[FAIL] LS07: expected cumulative acq=35 (delta=25), got %d\n",
           g_s2[idx2].acquisitions);
    exit(1);
  }

  for (int i = 0; i < n2; i++) {
    int j = has_id(g_s1, n1, g_s2[i].id);
    if (j >= 0) {
      if (g_s2[i].acquisitions < g_s1[j].acquisitions ||
          g_s2[i].contended_acquisitions < g_s1[j].contended_acquisitions ||
          g_s2[i].failed_attempts < g_s1[j].failed_attempts) {
        printf("[FAIL] LS07: counter decreased without reset on id=%d\n",
               g_s2[i].id);
        exit(1);
      }
      uint da = g_s2[i].acquisitions - g_s1[j].acquisitions;
      uint dc = g_s2[i].contended_acquisitions - g_s1[j].contended_acquisitions;
      uint df = g_s2[i].failed_attempts - g_s1[j].failed_attempts;
      if (dc > da || df < dc) {
        printf("[FAIL] LS07: delta invariant broken on id=%d\n", g_s2[i].id);
        exit(1);
      }
    }
  }

  // Part B: Explicit reset clears baseline to 0 for quiescent target lock.
  if (lockstat_ctl(LOCKSTAT_CTL_RESET) != 0) {
    printf("[FAIL] LS07: reset failed\n");
    exit(1);
  }

  int n3 = lockstat(g_s3, MAX_LOCKS);
  verify_snapshot(g_s3, n3, "LS07-after-reset");
  if (has_id(g_s3, n3, target_id) >= 0) {
    printf("[FAIL] LS07: target pipe still exported immediately after reset\n");
    exit(1);
  }

  for (int i = 0; i < 12; i++) {
    if (write(p[1], "c", 1) != 1) {
      printf("[FAIL] LS07: post-reset write failed\n");
      exit(1);
    }
  }

  int n_post = lockstat(g_s3, MAX_LOCKS);
  verify_snapshot(g_s3, n_post, "LS07-post-reset");
  int idx_post = has_id(g_s3, n_post, target_id);
  if (idx_post < 0) {
    printf("[FAIL] LS07: target pipe missing after post-reset writes\n");
    exit(1);
  }
  if (g_s3[idx_post].acquisitions != 12) {
    printf("[FAIL] LS07: expected post-reset acq=12, got %d\n",
           g_s3[idx_post].acquisitions);
    exit(1);
  }

  close(p[0]);
  close(p[1]);

  // Part C: Concurrent resets while writers keep acquiring locks.
  int rp[2];
  if (pipe(rp) < 0) {
    printf("[FAIL] LS07: sync pipe failed\n");
    exit(1);
  }
  for (int w = 0; w < 2; w++) {
    int pid = fork();
    if (pid < 0) {
      printf("[FAIL] LS07: fork writer failed\n");
      exit(1);
    }
    if (pid == 0) {
      close(rp[0]);
      write(rp[1], "1", 1);
      for (int i = 0; i < 140; i++) {
        char *m = sbrk(4096);
        if (m != (char *)-1) {
          m[0] = (char)i;
          sbrk(-4096);
        }
      }
      close(rp[1]);
      exit(0);
    }
  }
  close(rp[1]);
  char s;
  read(rp[0], &s, 1);
  read(rp[0], &s, 1);
  close(rp[0]);

  for (int k = 0; k < 30; k++) {
    if ((k % 3) == 0 && lockstat_ctl(LOCKSTAT_CTL_RESET) != 0) {
      printf("[FAIL] LS07: concurrent reset failed\n");
      exit(1);
    }
    int n_cur = lockstat(g_s3, MAX_LOCKS);
    verify_snapshot(g_s3, n_cur, "LS07-concurrent-reset");
  }
  wait(0);
  wait(0);

  printf(
    "[PASS] LS07: Delta (25), reset->12, and concurrent resets verified\n");
}

// LS08: Registry capacity overflow handling and slot reuse after close.
static void
run_ls08(void)
{
  int cap = lockstat_ctl(LOCKSTAT_CTL_CAP);
  int cnt0 = lockstat_ctl(LOCKSTAT_CTL_COUNT);
  int drop0 = lockstat_ctl(LOCKSTAT_CTL_DROPPED);
  if (cap <= 0 || cnt0 < 0 || drop0 < 0) {
    printf("[FAIL] LS08: lockstat_ctl info query failed\n");
    exit(1);
  }

  int sync_p[2], ready_p[2];
  if (pipe(sync_p) < 0 || pipe(ready_p) < 0) {
    printf("[FAIL] LS08: control pipe failed\n");
    exit(1);
  }

  // Each child keeps 5 fds (0,1,2,sync_p[0],ready_p[1]) + 5 pipes (10 fds) < NOFILE(16).
  const int pipes_per_child = 5;
  int need = cap - cnt0 + 4;
  if (need < 5)
    need = 5;
  int nchild = (need + pipes_per_child - 1) / pipes_per_child;
  if (nchild > 9)
    nchild = 9;

  for (int c = 0; c < nchild; c++) {
    int pid = fork();
    if (pid < 0) {
      printf("[FAIL] LS08: fork failed\n");
      exit(1);
    }
    if (pid == 0) {
      close(sync_p[1]);
      close(ready_p[0]);
      int fds[5][2];
      int opened = 0;
      for (int k = 0; k < pipes_per_child; k++) {
        if (pipe(fds[k]) < 0)
          break;
        write(fds[k][1], "o", 1);
        opened++;
      }
      write(ready_p[1], "r", 1);
      char ch;
      read(sync_p[0], &ch, 1); // block until parent closes sync_p[1]
      for (int k = 0; k < opened; k++) {
        close(fds[k][0]);
        close(fds[k][1]);
      }
      close(sync_p[0]);
      close(ready_p[1]);
      exit(opened == pipes_per_child ? 0 : 1);
    }
  }

  close(sync_p[0]);
  close(ready_p[1]);

  char ch;
  for (int c = 0; c < nchild; c++) {
    if (read(ready_p[0], &ch, 1) != 1) {
      printf("[FAIL] LS08: ready read failed\n");
      exit(1);
    }
  }

  int cnt_full = lockstat_ctl(LOCKSTAT_CTL_COUNT);
  int drop_full = lockstat_ctl(LOCKSTAT_CTL_DROPPED);
  if (cnt_full != cap) {
    printf("[FAIL] LS08: expected full registry count==%d, got %d\n", cap,
           cnt_full);
    exit(1);
  }
  if (drop_full <= drop0) {
    printf("[FAIL] LS08: expected dropped > %d on overflow, got %d\n", drop0,
           drop_full);
    exit(1);
  }

  int n_full = lockstat(g_s0, MAX_LOCKS);
  verify_snapshot(g_s0, n_full, "LS08-full");

  // Extra pipe created while registry is full must still operate safely.
  int extra_p[2];
  if (pipe(extra_p) < 0) {
    printf("[FAIL] LS08: extra pipe failed while full\n");
    exit(1);
  }
  char ech = 'e';
  if (write(extra_p[1], &ech, 1) != 1 || read(extra_p[0], &ech, 1) != 1 ||
      ech != 'e') {
    printf("[FAIL] LS08: extra pipe IO failed while full\n");
    exit(1);
  }
  close(extra_p[0]);
  close(extra_p[1]);

  // Release all dynamic pipe locks held by children.
  close(sync_p[1]);
  close(ready_p[0]);
  for (int c = 0; c < nchild; c++) {
    int st = 0;
    if (wait(&st) < 0 || st != 0) {
      printf("[FAIL] LS08: child %d failed\n", c);
      exit(1);
    }
  }

  int cnt_after = lockstat_ctl(LOCKSTAT_CTL_COUNT);
  if (cnt_after != cnt0) {
    printf("[FAIL] LS08: registry slot leak (before=%d, after=%d)\n", cnt0,
           cnt_after);
    exit(1);
  }

  // Verify freed slots can be reused by new pipe locks.
  int nb = lockstat(g_s0, MAX_LOCKS);
  verify_snapshot(g_s0, nb, "LS08-reuse-before");

  int reuse_p[2];
  if (pipe(reuse_p) < 0) {
    printf("[FAIL] LS08: reuse pipe failed\n");
    exit(1);
  }
  for (int i = 0; i < 12; i++) {
    if (write(reuse_p[1], "r", 1) != 1) {
      printf("[FAIL] LS08: reuse write failed\n");
      exit(1);
    }
  }

  int na = lockstat(g_s1, MAX_LOCKS);
  verify_snapshot(g_s1, na, "LS08-reuse-after");

  struct lockstat reuse_rec;
  int found = find_new_pipe(g_s0, nb, g_s1, na, &reuse_rec);
  close(reuse_p[0]);
  close(reuse_p[1]);

  if (found != 1 || reuse_rec.acquisitions != 12) {
    printf("[FAIL] LS08: slot reuse failed (found=%d, acq=%d)\n", found,
           reuse_rec.acquisitions);
    exit(1);
  }

  int cnt_final = lockstat_ctl(LOCKSTAT_CTL_COUNT);
  if (cnt_final != cnt0) {
    printf("[FAIL] LS08: final slot count mismatch (%d != %d)\n", cnt_final,
           cnt0);
    exit(1);
  }

  printf("[PASS] LS08: Overflow safe (cap=%d, dropped=%d->%d) and slot reused "
         "(id=%d)\n",
         cap, drop0, drop_full, reuse_rec.id);
}

static void
make_stress_filename(char *buf, int idx)
{
  // Keep filename <= 14 chars (DIRSIZ).
  char *pfx = "lst_";
  int p = 0;
  while (pfx[p]) {
    buf[p] = pfx[p];
    p++;
  }
  buf[p++] = '0' + (idx / 10) % 10;
  buf[p++] = '0' + (idx % 10);
  buf[p] = '\0';
}

// Heavy stress round: fork/exit, sbrk/pipe contention, snapshot/reset, file I/O.
static void
run_stress_round(int round_idx, int total_rounds, int alternating_reset,
                 uint *out_acq, uint *out_cont, uint *out_fail,
                 int *out_reg_active)
{
  int cnt0 = lockstat_ctl(LOCKSTAT_CTL_COUNT);
  int drop0 = lockstat_ctl(LOCKSTAT_CTL_DROPPED);
  if (cnt0 < 0 || drop0 < 0) {
    printf("[FAIL] STRESS: lockstat_ctl info query failed\n");
    exit(1);
  }
  if (lockstat_ctl(LOCKSTAT_CTL_RESET) != 0) {
    printf("[FAIL] STRESS: reset failed\n");
    exit(1);
  }

  const int nworkers = 4;
  int shared_p[2], ready_p[2];
  if (pipe(shared_p) < 0 || pipe(ready_p) < 0) {
    printf("[FAIL] STRESS: pipe failed\n");
    exit(1);
  }

  for (int k = 0; k < 16; k++) {
    if (write(shared_p[1], "s", 1) != 1) {
      printf("[FAIL] STRESS: preload shared pipe failed\n");
      exit(1);
    }
  }

  for (int w = 0; w < nworkers; w++) {
    int pid = fork();
    if (pid < 0) {
      printf("[FAIL] STRESS: fork worker failed\n");
      exit(1);
    }
    if (pid == 0) {
      close(ready_p[0]);
      write(ready_p[1], "w", 1);
      close(ready_p[1]);

      char fname[16];
      make_stress_filename(fname, w);
      char buf[64];
      for (int k = 0; k < (int)sizeof(buf); k++)
        buf[k] = (char)('A' + (k % 26));

      for (int it = 0; it < 20; it++) {
        // 1. Process creation/exit churn
        int gpid = fork();
        if (gpid == 0)
          exit(0);
        if (gpid > 0)
          wait(0);

        // 2. Shared pipe multi-core contention
        char pch;
        if (read(shared_p[0], &pch, 1) == 1)
          write(shared_p[1], &pch, 1);

        // 3. Memory allocator contention
        for (int m = 0; m < 8; m++) {
          char *p = sbrk(4096);
          if (p != (char *)-1) {
            p[0] = (char)it;
            sbrk(-4096);
          }
        }

        // 4. Dynamic pipe registration/unregistration
        for (int dp = 0; dp < 2; dp++) {
          int lp[2];
          if (pipe(lp) >= 0) {
            char ch = 'k';
            write(lp[1], &ch, 1);
            read(lp[0], &ch, 1);
            close(lp[0]);
            close(lp[1]);
          }
        }

        // 5. File I/O exercising bcache, itable, log, sleeplock, virtio_disk
        if ((it & 3) == 0) {
          int fd = open(fname, O_CREATE | O_RDWR);
          if (fd < 0) {
            printf("[FAIL] STRESS: open create %s failed\n", fname);
            exit(1);
          }
          if (write(fd, buf, sizeof(buf)) != sizeof(buf)) {
            printf("[FAIL] STRESS: file write failed\n");
            close(fd);
            unlink(fname);
            exit(1);
          }
          close(fd);

          fd = open(fname, O_RDONLY);
          if (fd < 0) {
            printf("[FAIL] STRESS: open read failed\n");
            unlink(fname);
            exit(1);
          }
          char rbuf[64];
          if (read(fd, rbuf, sizeof(rbuf)) != sizeof(rbuf)) {
            printf("[FAIL] STRESS: file read failed\n");
            close(fd);
            unlink(fname);
            exit(1);
          }
          close(fd);
          if (unlink(fname) < 0) {
            printf("[FAIL] STRESS: unlink %s failed\n", fname);
            exit(1);
          }
        }

        // 6. Concurrent lockstat snapshot verification
        int n = lockstat(g_s0, MAX_LOCKS);
        verify_snapshot(g_s0, n, "STRESS-worker");
      }
      close(shared_p[0]);
      close(shared_p[1]);
      exit(0);
    }
  }

  close(ready_p[1]);
  char rch;
  for (int w = 0; w < nworkers; w++)
    read(ready_p[0], &rch, 1);
  close(ready_p[0]);

  for (int k = 0; k < 40; k++) {
    if (alternating_reset && (k % 12) == 6) {
      if (lockstat_ctl(LOCKSTAT_CTL_RESET) != 0) {
        printf("[FAIL] STRESS: alternating reset failed\n");
        exit(1);
      }
    }
    int n = lockstat(g_s1, MAX_LOCKS);
    verify_snapshot(g_s1, n, "STRESS-parent");
    pause(1);
  }

  for (int w = 0; w < nworkers; w++) {
    int st = 0;
    if (wait(&st) < 0 || st != 0) {
      printf("[FAIL] STRESS: worker %d failed\n", w);
      exit(1);
    }
  }

  close(shared_p[0]);
  close(shared_p[1]);
  sync();

  int cnt_after = lockstat_ctl(LOCKSTAT_CTL_COUNT);
  int drop_after = lockstat_ctl(LOCKSTAT_CTL_DROPPED);
  int cap = lockstat_ctl(LOCKSTAT_CTL_CAP);
  if (cnt_after != cnt0) {
    printf("[FAIL] STRESS: registry slot leak in cycle %d/%d (before=%d, "
           "after=%d)\n",
           round_idx, total_rounds, cnt0, cnt_after);
    exit(1);
  }
  if (drop_after != drop0) {
    printf("[FAIL] STRESS: unexpected registry overflow in cycle %d/%d "
           "(dropped %d->%d)\n",
           round_idx, total_rounds, drop0, drop_after);
    exit(1);
  }

  int n_end = lockstat(g_s0, MAX_LOCKS);
  verify_snapshot(g_s0, n_end, "STRESS-final");
  uint total_acq = 0;
  uint total_cont = 0;
  uint total_fail = 0;
  for (int i = 0; i < n_end; i++) {
    total_acq += g_s0[i].acquisitions;
    total_cont += g_s0[i].contended_acquisitions;
    total_fail += g_s0[i].failed_attempts;
  }

  if (total_rounds > 1) {
    printf("[CYCLE %d/%d] reg_active=%d/%d dropped=%d exported=%d acq=%d "
           "contended=%d failed=%d leak=0 OK\n",
           round_idx, total_rounds, cnt_after, cap, drop_after, n_end,
           total_acq, total_cont, total_fail);
  }

  if (out_acq)
    *out_acq = total_acq;
  if (out_cont)
    *out_cont = total_cont;
  if (out_fail)
    *out_fail = total_fail;
  if (out_reg_active)
    *out_reg_active = cnt_after;
}

static void
run_stress(void)
{
  printf("=== BAT DAU STRESS WORKLOAD ===\n");
  uint acq = 0, cont = 0, fail = 0;
  int reg_active = 0;
  run_stress_round(1, 1, 0, &acq, &cont, &fail, &reg_active);
  printf("[PASS] STRESS: reg=%d (leak=0), total_acq=%d, contended=%d, all "
         "invariants OK\n",
         reg_active, acq, cont);
  printf("=== STRESS_TEST: [PASS] ===\n");
}

static void
run_long_stress(int cycles)
{
  if (cycles < 1)
    cycles = 1;
  printf("=== BAT DAU LONG STRESS (%d CYCLES) ===\n", cycles);
  int cap = lockstat_ctl(LOCKSTAT_CTL_CAP);
  uint sum_acq = 0;
  int last_reg = 0;
  for (int c = 1; c <= cycles; c++) {
    uint acq = 0, cont = 0, fail = 0;
    run_stress_round(c, cycles, 1, &acq, &cont, &fail, &last_reg);
    sum_acq += acq;
  }
  printf("[PASS] LONG_STRESS: cycles=%d reg_active=%d/%d (leak=0) "
         "total_acq=%d all invariants OK\n",
         cycles, last_reg, cap, sum_acq);
  printf("=== LONG_STRESS_TEST: [PASS] ===\n");
}

static void
run_pulse(int duration_ticks, int post_wait_ticks)
{
  if (duration_ticks < 5)
    duration_ticks = 5;
  if (duration_ticks > 100)
    duration_ticks = 100;
  if (post_wait_ticks < 0)
    post_wait_ticks = 0;
  if (post_wait_ticks > 100)
    post_wait_ticks = 100;

  int shared_p[2];
  if (pipe(shared_p) < 0)
    exit(1);
  for (int k = 0; k < 32; k++)
    write(shared_p[1], "p", 1);

  uint t0 = uptime();
  const int nworkers = 4;
  for (int w = 0; w < nworkers; w++) {
    int pid = fork();
    if (pid == 0) {
      char ch;
      while ((int)(uptime() - t0) < duration_ticks) {
        if (read(shared_p[0], &ch, 1) == 1)
          write(shared_p[1], &ch, 1);
        char *m = sbrk(4096);
        if (m != (char *)-1) {
          m[0] = ch;
          sbrk(-4096);
        }
        int lp[2];
        if (pipe(lp) >= 0) {
          write(lp[1], &ch, 1);
          read(lp[0], &ch, 1);
          close(lp[0]);
          close(lp[1]);
        }
      }
      close(shared_p[0]);
      close(shared_p[1]);
      exit(0);
    }
  }

  for (int w = 0; w < nworkers; w++)
    wait(0);
  close(shared_p[0]);
  close(shared_p[1]);
  if (post_wait_ticks > 0)
    pause(post_wait_ticks);
  printf("[PULSE_DONE]\n");
}

static void
run_bench(char *mode, char *ctl, int iters)
{
  if (strcmp(ctl, "off") == 0) {
    if (lockstat_ctl(LOCKSTAT_CTL_DISABLE) < 0) {
      printf("[FAIL] BENCH: disable failed\n");
      exit(1);
    }
  } else if (strcmp(ctl, "on") == 0) {
    if (lockstat_ctl(LOCKSTAT_CTL_ENABLE) < 0 ||
        lockstat_ctl(LOCKSTAT_CTL_RESET) != 0) {
      printf("[FAIL] BENCH: enable/reset failed\n");
      exit(1);
    }
  } else if (strcmp(ctl, "skip") != 0) {
    printf("[FAIL] BENCH: unknown ctl '%s'\n", ctl);
    exit(1);
  }

  if (strcmp(mode, "light") == 0) {
    if (iters <= 0)
      iters = 8000;
    int p[2];
    if (pipe(p) < 0) {
      printf("[FAIL] BENCH: pipe failed\n");
      exit(1);
    }

    uint ta = uptime();
    while (uptime() == ta)
      ;
    uint t0 = uptime();
    printf("[BENCH_START]\n");

    char ch = 'b';
    volatile uint sink = 0;
    for (int i = 0; i < iters; i++) {
      if (write(p[1], &ch, 1) != 1 || read(p[0], &ch, 1) != 1) {
        printf("[FAIL] BENCH: light pipe IO failed\n");
        exit(1);
      }
      char *m = sbrk(4096);
      if (m != (char *)-1) {
        m[0] = (char)(i & 0xff);
        sink += (uint)m[0];
        sbrk(-4096);
      }
      sink += uptime();
    }

    uint t1 = uptime();
    printf("[BENCH_END] ticks=%d ops=%d sink=%d\n", (int)(t1 - t0), iters,
           (int)sink);
    close(p[0]);
    close(p[1]);

    if (strcmp(ctl, "on") == 0) {
      int n = lockstat(g_s0, MAX_LOCKS);
      verify_snapshot(g_s0, n, "BENCH-light");
      uint acq = 0, cont = 0, fail = 0;
      for (int i = 0; i < n; i++) {
        acq += g_s0[i].acquisitions;
        cont += g_s0[i].contended_acquisitions;
        fail += g_s0[i].failed_attempts;
      }
      printf("[BENCH_STATS] locks=%d acq=%d cont=%d fail=%d snaps=0\n", n, acq,
             cont, fail);
    }
    printf("=== BENCH_TEST: [PASS] ===\n");
    return;
  }

  int with_reader = (strcmp(mode, "reader") == 0);
  if (strcmp(mode, "contended") != 0 && !with_reader) {
    printf("[FAIL] BENCH: unknown mode '%s'\n", mode);
    exit(1);
  }
  if (iters <= 0)
    iters = 4000;

  const int nworkers = 4;
  int shared_p[2], ready_p[2], go_p[2], done_p[2], snap_p[2];
  if (pipe(shared_p) < 0 || pipe(ready_p) < 0 || pipe(go_p) < 0 ||
      pipe(done_p) < 0 || pipe(snap_p) < 0) {
    printf("[FAIL] BENCH: pipe setup failed\n");
    exit(1);
  }
  for (int k = 0; k < 32; k++) {
    if (write(shared_p[1], "x", 1) != 1) {
      printf("[FAIL] BENCH: preload failed\n");
      exit(1);
    }
  }

  for (int w = 0; w < nworkers; w++) {
    int pid = fork();
    if (pid < 0) {
      printf("[FAIL] BENCH: fork worker failed\n");
      exit(1);
    }
    if (pid == 0) {
      close(ready_p[0]);
      close(go_p[1]);
      close(done_p[0]);
      close(snap_p[0]);
      close(snap_p[1]);

      write(ready_p[1], "r", 1);
      close(ready_p[1]);

      char g;
      while (read(go_p[0], &g, 1) > 0)
        ;
      close(go_p[0]);

      char ch;
      volatile uint sink = 0;
      for (int j = 0; j < iters; j++) {
        if (read(shared_p[0], &ch, 1) == 1)
          write(shared_p[1], &ch, 1);
        char *m = sbrk(4096);
        if (m != (char *)-1) {
          m[0] = (char)(j & 0xff);
          sink += (uint)m[0];
          sbrk(-4096);
        }
        sink += uptime();
        if ((j & 7) == 0) {
          int lp[2];
          if (pipe(lp) >= 0) {
            write(lp[1], "c", 1);
            read(lp[0], &ch, 1);
            close(lp[0]);
            close(lp[1]);
          }
        }
      }

      close(shared_p[0]);
      close(shared_p[1]);
      char sig_ch = (sink & 1) ? 'D' : 'd';
      write(done_p[1], &sig_ch, 1);
      close(done_p[1]);
      exit(0);
    }
  }

  int reader_pid = -1;
  if (with_reader) {
    reader_pid = fork();
    if (reader_pid < 0) {
      printf("[FAIL] BENCH: fork reader failed\n");
      exit(1);
    }
    if (reader_pid == 0) {
      close(shared_p[0]);
      close(shared_p[1]);
      close(ready_p[0]);
      close(go_p[1]);
      close(done_p[0]);
      close(done_p[1]);
      close(snap_p[0]);

      write(ready_p[1], "r", 1);
      close(ready_p[1]);

      char g;
      while (read(go_p[0], &g, 1) > 0)
        ;
      close(go_p[0]);

      for (uint snaps = 1;; snaps++) {
        int n = lockstat(g_s0, MAX_LOCKS);
        if (n < 0)
          exit(1);
        verify_snapshot(g_s0, n, "BENCH-reader");
        if ((snaps & 7) == 0) {
          char sb = 's';
          if (write(snap_p[1], &sb, 1) != 1)
            break;
          if (pause(1) < 0)
            break;
        }
      }
      close(snap_p[1]);
      exit(0);
    }
  }

  close(ready_p[1]);
  close(go_p[0]);
  close(done_p[1]);
  close(snap_p[1]);

  int nready = nworkers + (with_reader ? 1 : 0);
  char sig;
  for (int i = 0; i < nready; i++) {
    if (read(ready_p[0], &sig, 1) != 1) {
      printf("[FAIL] BENCH: ready sync failed\n");
      exit(1);
    }
  }
  close(ready_p[0]);

  uint ta = uptime();
  while (uptime() == ta)
    ;
  uint t0 = uptime();
  printf("[BENCH_START]\n");

  close(go_p[1]);

  for (int i = 0; i < nworkers; i++) {
    if (read(done_p[0], &sig, 1) != 1) {
      printf("[FAIL] BENCH: worker done sync failed\n");
      exit(1);
    }
  }
  close(done_p[0]);

  uint t1 = uptime();
  int total_ops = nworkers * iters;
  printf("[BENCH_END] ticks=%d ops=%d\n", (int)(t1 - t0), total_ops);

  uint snaps = 0;
  if (with_reader)
    kill(reader_pid);

  int nwait = nworkers + (with_reader ? 1 : 0);
  for (int i = 0; i < nwait; i++) {
    int st = 0;
    int cpid = wait(&st);
    if (cpid < 0) {
      printf("[FAIL] BENCH: wait failed\n");
      exit(1);
    }
    if (with_reader && cpid == reader_pid) {
      if (st != 0 && st != -1) {
        printf("[FAIL] BENCH: reader exited abnormally (%d)\n", st);
        exit(1);
      }
    } else if (st != 0) {
      printf("[FAIL] BENCH: child exited abnormally (%d)\n", st);
      exit(1);
    }
  }

  if (with_reader) {
    char buf[32];
    int nr;
    while ((nr = read(snap_p[0], buf, sizeof(buf))) > 0)
      snaps += (uint)nr * 8;
  }
  close(snap_p[0]);

  close(shared_p[0]);
  close(shared_p[1]);

  if (strcmp(ctl, "on") == 0) {
    int n = lockstat(g_s0, MAX_LOCKS);
    verify_snapshot(g_s0, n, "BENCH-final");
    uint acq = 0, cont = 0, fail = 0;
    for (int i = 0; i < n; i++) {
      acq += g_s0[i].acquisitions;
      cont += g_s0[i].contended_acquisitions;
      fail += g_s0[i].failed_attempts;
    }
    printf("[BENCH_STATS] locks=%d acq=%d cont=%d fail=%d snaps=%d\n", n, acq,
           cont, fail, snaps);
  }
  printf("=== BENCH_TEST: [PASS] ===\n");
}

static void
run_contention_demo(int expect_contention)
{
  printf("=== BAT DAU LOCK CONTENTION DEMO ===\n");
  if (lockstat_ctl(LOCKSTAT_CTL_RESET) != 0) {
    printf("[FAIL] lockstat_ctl reset failed\n");
    exit(1);
  }

  run_contention_workload(4, 150);

  int n = lockstat(g_s0, MAX_LOCKS);
  if (n <= 0) {
    printf("[FAIL] No locks exported\n");
    exit(1);
  }
  verify_snapshot(g_s0, n, "CONTENTION");

  uint total_acq = 0;
  uint total_contended = 0;
  uint total_failed = 0;

  printf("[DEMO] Danh sach lock co tranh chap (contended > 0):\n");
  for (int i = 0; i < n; i++) {
    total_acq += g_s0[i].acquisitions;
    total_contended += g_s0[i].contended_acquisitions;
    total_failed += g_s0[i].failed_attempts;

    if (g_s0[i].contended_acquisitions > 0) {
      printf("  - [id=%d] %s: acquires=%d, contended=%d, failed_spins=%d\n",
             g_s0[i].id, g_s0[i].name, g_s0[i].acquisitions,
             g_s0[i].contended_acquisitions, g_s0[i].failed_attempts);
    }
  }

  printf("[DEMO] Tong hop: acquires=%d, contended=%d, failed_spins=%d\n",
         total_acq, total_contended, total_failed);

  if (total_contended > 0) {
    printf("[PASS] Contention xay ra hop le tren moi truong da CPU\n");
  } else if (expect_contention) {
    printf("[FAIL] Khong phat hien contention tren moi truong da CPU\n");
    exit(1);
  } else {
    printf(
      "[INFO] Chay tren moi truong 1 CPU hoac khong co tranh chap spinlock\n");
  }

  printf("=== CONTENTION_TEST: [PASS] ===\n");
}

static int
parse_expect_contention(int argc, char *argv[])
{
  for (int i = 1; i < argc; i++) {
    if (strcmp(argv[i], "--cpus=1") == 0)
      return 0;
  }
  return 1;
}

int
main(int argc, char *argv[])
{
  int expect_contention = parse_expect_contention(argc, argv);

  if (argc >= 2) {
    if (strcmp(argv[1], "contention") == 0) {
      run_contention_demo(expect_contention);
      exit(0);
    }
    if (strcmp(argv[1], "stress") == 0) {
      run_stress();
      exit(0);
    }
    if (strcmp(argv[1], "longstress") == 0) {
      int cycles = (argc >= 3) ? atoi(argv[2]) : 5;
      run_long_stress(cycles);
      exit(0);
    }
    if (strcmp(argv[1], "pulse") == 0) {
      int ticks = (argc >= 3) ? atoi(argv[2]) : 15;
      int wait_ticks = (argc >= 4) ? atoi(argv[3]) : 0;
      run_pulse(ticks, wait_ticks);
      exit(0);
    }
    if (strcmp(argv[1], "bench") == 0) {
      if (argc < 4) {
        printf("Usage: locktest bench <light|contended|reader> <skip|off|on> "
               "[iters]\n");
        exit(1);
      }
      int iters = (argc >= 5) ? atoi(argv[4]) : 0;
      run_bench(argv[2], argv[3], iters);
      exit(0);
    }
    if (strcmp(argv[1], "boundary") == 0) {
      run_boundary_checks();
      printf("=== BOUNDARY_TEST: [PASS] ===\n");
      exit(0);
    }
    if (strcmp(argv[1], "ls01") == 0) {
      run_ls01();
      exit(0);
    }
    if (strcmp(argv[1], "ls02") == 0) {
      run_ls02();
      exit(0);
    }
    if (strcmp(argv[1], "ls03") == 0) {
      run_ls03(expect_contention);
      exit(0);
    }
    if (strcmp(argv[1], "ls04") == 0) {
      run_ls04();
      exit(0);
    }
    if (strcmp(argv[1], "ls05") == 0) {
      run_ls05();
      exit(0);
    }
    if (strcmp(argv[1], "ls06") == 0) {
      run_ls06();
      exit(0);
    }
    if (strcmp(argv[1], "ls07") == 0) {
      run_ls07();
      exit(0);
    }
    if (strcmp(argv[1], "ls08") == 0) {
      run_ls08();
      exit(0);
    }
  }

  printf("=== BAT DAU LOCKTEST (LS01-LS08 + BOUNDARY) ===\n");
  run_boundary_checks();
  run_ls01();
  run_ls02();
  run_ls03(expect_contention);
  run_ls04();
  run_ls05();
  run_ls06();
  run_ls07();
  run_ls08();
  printf("=== LOCKTEST: [PASS] ===\n");
  exit(0);
}
