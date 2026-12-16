#include "kernel/types.h"
#include "kernel/stat.h"
#include "user/user.h"

#define MAX_LOCKS 256

struct lockstat g_stats[MAX_LOCKS];
struct lockstat g_s1[MAX_LOCKS];
struct lockstat g_s2[MAX_LOCKS];
struct lockstat g_delta[MAX_LOCKS];

void
sort_stats(struct lockstat *arr, int n, int sort_by_acq)
{
  for (int i = 0; i < n - 1; i++) {
    for (int j = 0; j < n - i - 1; j++) {
      int swap = 0;
      if (sort_by_acq) {
        if (arr[j].acquisitions < arr[j + 1].acquisitions)
          swap = 1;
      } else {
        if (arr[j].contended_acquisitions < arr[j + 1].contended_acquisitions)
          swap = 1;
        else if (arr[j].contended_acquisitions ==
                   arr[j + 1].contended_acquisitions &&
                 arr[j].failed_attempts < arr[j + 1].failed_attempts)
          swap = 1;
      }
      if (swap) {
        struct lockstat tmp = arr[j];
        arr[j] = arr[j + 1];
        arr[j + 1] = tmp;
      }
    }
  }
}

void
print_pad(char *s, int width)
{
  int len = strlen(s);
  printf("%s", s);
  for (int i = len; i < width; i++)
    printf(" ");
}

void
print_num_pad(uint val, int width)
{
  char buf[16];
  int idx = 0;
  if (val == 0) {
    buf[idx++] = '0';
  } else {
    uint tmp = val;
    char rev[16];
    int r = 0;
    while (tmp > 0) {
      rev[r++] = '0' + (tmp % 10);
      tmp /= 10;
    }
    while (r > 0)
      buf[idx++] = rev[--r];
  }
  buf[idx] = 0;
  print_pad(buf, width);
}

void
print_table(struct lockstat *arr, int n)
{
  print_pad("ID", 8);
  print_pad("LOCK NAME", 18);
  print_pad("ACQUIRES", 14);
  print_pad("CONTENDED", 14);
  printf("FAILED_SPINS\n");
  printf(
    "--------------------------------------------------------------------\n");
  for (int i = 0; i < n; i++) {
    print_num_pad(arr[i].id, 8);
    print_pad(arr[i].name, 18);
    print_num_pad(arr[i].acquisitions, 14);
    print_num_pad(arr[i].contended_acquisitions, 14);
    printf("%u\n", arr[i].failed_attempts);
  }
}

void
print_raw(struct lockstat *arr, int n)
{
  printf("ID\tNAME\tACQUIRES\tCONTENDED\tFAILED_SPINS\n");
  for (int i = 0; i < n; i++) {
    printf("%u\t%s\t%u\t%u\t%u\n", arr[i].id, arr[i].name, arr[i].acquisitions,
           arr[i].contended_acquisitions, arr[i].failed_attempts);
  }
}

static void
print_usage(void)
{
  printf("Usage: lockstat [--raw] [--sort=contended|--sort=acquires]\n");
  printf("       lockstat <info|reset|enable|disable|delta [sec] [--raw]>\n");
}

int
main(int argc, char *argv[])
{
  if (argc >= 2 && strcmp(argv[1], "reset") == 0) {
    if (lockstat_ctl(LOCKSTAT_CTL_RESET) < 0) {
      printf("lockstat: reset failed\n");
      exit(1);
    }
    printf("lockstat: counters reset to 0\n");
    exit(0);
  }

  if (argc >= 2 &&
      (strcmp(argv[1], "enable") == 0 || strcmp(argv[1], "on") == 0)) {
    if (lockstat_ctl(LOCKSTAT_CTL_ENABLE) < 0) {
      printf("lockstat: enable failed\n");
      exit(1);
    }
    printf("lockstat: tracking enabled\n");
    exit(0);
  }

  if (argc >= 2 &&
      (strcmp(argv[1], "disable") == 0 || strcmp(argv[1], "off") == 0)) {
    if (lockstat_ctl(LOCKSTAT_CTL_DISABLE) < 0) {
      printf("lockstat: disable failed\n");
      exit(1);
    }
    printf("lockstat: tracking disabled\n");
    exit(0);
  }

  if (argc >= 2 && strcmp(argv[1], "info") == 0) {
    int cap = lockstat_ctl(LOCKSTAT_CTL_CAP);
    int cnt = lockstat_ctl(LOCKSTAT_CTL_COUNT);
    int dropped = lockstat_ctl(LOCKSTAT_CTL_DROPPED);
    int enabled = lockstat_ctl(LOCKSTAT_CTL_STATUS);
    if (cap < 0 || cnt < 0 || dropped < 0 || enabled < 0) {
      printf("lockstat: info failed\n");
      exit(1);
    }
    printf("lockstat registry: active=%d capacity=%d dropped=%d enabled=%d\n",
           cnt, cap, dropped, enabled);
    exit(0);
  }

  if (argc >= 2 && strcmp(argv[1], "delta") == 0) {
    int ticks = 10;
    int raw_mode = 0;
    int seen_sec = 0;
    for (int i = 2; i < argc; i++) {
      if (strcmp(argv[i], "--raw") == 0) {
        raw_mode = 1;
      } else if (!seen_sec && argv[i][0] != '-') {
        ticks = atoi(argv[i]) * 10;
        seen_sec = 1;
      } else {
        printf("lockstat: unknown option '%s'\n", argv[i]);
        print_usage();
        exit(1);
      }
    }
    if (ticks <= 0)
      ticks = 10;

    int n1 = lockstat(g_s1, MAX_LOCKS);
    if (n1 < 0) {
      printf("lockstat: snapshot 1 failed\n");
      exit(1);
    }
    pause(ticks);
    int n2 = lockstat(g_s2, MAX_LOCKS);
    if (n2 < 0) {
      printf("lockstat: snapshot 2 failed\n");
      exit(1);
    }

    int nd = 0;
    for (int i = 0; i < n2; i++) {
      uint acq1 = 0, con1 = 0, fail1 = 0;
      for (int j = 0; j < n1; j++) {
        if (g_s2[i].id == g_s1[j].id) {
          acq1 = g_s1[j].acquisitions;
          con1 = g_s1[j].contended_acquisitions;
          fail1 = g_s1[j].failed_attempts;
          break;
        }
      }
      uint da = g_s2[i].acquisitions >= acq1 ? (g_s2[i].acquisitions - acq1)
                                             : g_s2[i].acquisitions;
      uint dc = g_s2[i].contended_acquisitions >= con1
                  ? (g_s2[i].contended_acquisitions - con1)
                  : g_s2[i].contended_acquisitions;
      uint df = g_s2[i].failed_attempts >= fail1
                  ? (g_s2[i].failed_attempts - fail1)
                  : g_s2[i].failed_attempts;
      if ((da > 0 || dc > 0 || df > 0) && nd < MAX_LOCKS) {
        g_delta[nd].id = g_s2[i].id;
        strcpy(g_delta[nd].name, g_s2[i].name);
        g_delta[nd].acquisitions = da;
        g_delta[nd].contended_acquisitions = dc;
        g_delta[nd].failed_attempts = df;
        nd++;
      }
    }
    sort_stats(g_delta, nd, 0);
    if (raw_mode) {
      print_raw(g_delta, nd);
    } else {
      printf("=== LOCKSTAT DELTA (%d ticks) ===\n", ticks);
      print_table(g_delta, nd);
    }
    exit(0);
  }

  int sort_by_acq = 0;
  int raw_mode = 0;
  for (int i = 1; i < argc; i++) {
    if (strcmp(argv[i], "-h") == 0 || strcmp(argv[i], "--help") == 0) {
      print_usage();
      exit(0);
    } else if (strcmp(argv[i], "--sort=acquires") == 0) {
      sort_by_acq = 1;
    } else if (strcmp(argv[i], "--sort=contended") == 0) {
      sort_by_acq = 0;
    } else if (strcmp(argv[i], "--raw") == 0) {
      raw_mode = 1;
    } else {
      printf("lockstat: unknown option '%s'\n", argv[i]);
      print_usage();
      exit(1);
    }
  }

  int n = lockstat(g_stats, MAX_LOCKS);
  if (n < 0) {
    printf("lockstat: syscall failed\n");
    exit(1);
  }

  sort_stats(g_stats, n, sort_by_acq);
  if (raw_mode)
    print_raw(g_stats, n);
  else
    print_table(g_stats, n);
  exit(0);
}
