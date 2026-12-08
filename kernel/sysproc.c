#include "types.h"
#include "riscv.h"
#include "defs.h"
#include "param.h"
#include "memlayout.h"
#include "spinlock.h"
#include "proc.h"
#include "vm.h"

uint64
sys_exit(void)
{
  int n;
  argint(0, &n);
  kexit(n);
  return 0; // not reached
}

uint64
sys_getpid(void)
{
  return myproc()->pid;
}

uint64
sys_fork(void)
{
  return kfork();
}

uint64
sys_wait(void)
{
  uint64 p;
  argaddr(0, &p);
  return kwait(p);
}

uint64
sys_sbrk(void)
{
  uint64 addr;
  int t;
  int n;

  argint(0, &n);
  argint(1, &t);
  addr = myproc()->sz;

  if (t == SBRK_EAGER || n < 0) {
    if (growproc(n) < 0) {
      return -1;
    }
  } else {
    // Lazily allocate memory for this process: increase its memory
    // size but don't allocate memory. If the processes uses the
    // memory, vmfault() will allocate it.
    if (addr + n < addr)
      return -1;
    if (addr + n > TRAPFRAME)
      return -1;
    myproc()->sz += n;
  }
  return addr;
}

uint64
sys_pause(void)
{
  int n;
  uint ticks0;

  argint(0, &n);
  if (n < 0)
    n = 0;
  acquire(&tickslock);
  ticks0 = ticks;
  while (ticks - ticks0 < n) {
    if (killed(myproc())) {
      release(&tickslock);
      return -1;
    }
    sleep_prepare(&ticks);
    release(&tickslock);
    sleep();
    acquire(&tickslock);
  }
  release(&tickslock);
  return 0;
}

uint64
sys_kill(void)
{
  int pid;

  argint(0, &pid);
  return kkill(pid);
}

// return how many clock tick interrupts have occurred
// since start.
uint64
sys_uptime(void)
{
  uint xticks;

  acquire(&tickslock);
  xticks = ticks;
  release(&tickslock);
  return xticks;
}
uint64
sys_panic_test(void)
{
  panic("backtrace panic test");
  return 0;
}

#define LOCKSTAT_CHUNK 8

uint64
sys_lockstat(void)
{
  uint64 addr;
  int max;
  argaddr(0, &addr);
  argint(1, &max);

  if (max < 0)
    return -1;
  if (max == 0)
    return 0;
  if (addr == 0)
    return -1;

  struct proc *p = myproc();
  struct lockstat chunk[LOCKSTAT_CHUNK];
  int cursor = 0;
  int total = 0;

  while (total < max) {
    int want = max - total;
    if (want > LOCKSTAT_CHUNK)
      want = LOCKSTAT_CHUNK;

    int got = lockstat_read_chunk(&cursor, chunk, want);
    if (got == 0)
      break;

    uint64 bytes = (uint64)got * sizeof(struct lockstat);
    uint64 dst = addr + (uint64)total * sizeof(struct lockstat);
    if (dst < addr || dst + bytes < dst)
      return -1;

    if (copyout(p->pagetable, p->sz, dst, (char *)chunk, bytes) < 0)
      return -1;

    total += got;
  }
  return total;
}

uint64
sys_lockstat_ctl(void)
{
  int cmd;
  argint(0, &cmd);

  switch (cmd) {
  case LOCKSTAT_CTL_RESET:
    lockstat_reset();
    return 0;
  case LOCKSTAT_CTL_CAP:
    return lockstat_cap();
  case LOCKSTAT_CTL_COUNT:
    return lockstat_count();
  case LOCKSTAT_CTL_DROPPED:
    return lockstat_dropped();
  case LOCKSTAT_CTL_ENABLE:
    return lockstat_set_enabled(1);
  case LOCKSTAT_CTL_DISABLE:
    return lockstat_set_enabled(0);
  case LOCKSTAT_CTL_STATUS:
    return lockstat_is_enabled();
  default:
    return -1;
  }
}

uint64
sys_kprof(void)
{
  int cmd, cap;
  uint64 buf;

  argint(0, &cmd);
  argaddr(1, &buf);
  argint(2, &cap);

  return kprof_control(cmd, buf, cap);
}
