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
extern void printalllockstat(void);

#define MAX_REG_LOCKS 128
extern struct spinlock *lock_registry[MAX_REG_LOCKS];
extern int n_reg_locks;

uint64
sys_lockstat(void)
{
  uint64 addr;
  int max;
  argaddr(0, &addr);
  argint(1, &max);

  if (max < 0)
    return -1;

  struct proc *p = myproc();
  struct lockstat ls;
  int count = 0;

  for (int i = 0; i < n_reg_locks && count < max; i++) {
    struct spinlock *lk = lock_registry[i];
    if (lk == 0)
      continue;

    if (lk->acquisitions > 0) {
      safestrcpy(ls.name, lk->name ? lk->name : "unnamed", sizeof(ls.name));
      ls.acquisitions = lk->acquisitions;
      ls.contended_acquisitions = lk->contended_acquisitions;
      ls.failed_attempts = lk->failed_attempts;

      if (copyout(p->pagetable, p->sz, addr + count * sizeof(struct lockstat),
                  (char *)&ls, sizeof(ls)) < 0) {
        return -1;
      }
      count++;
    }
  }
  return count;
}

extern struct spinlock *lock_registry[];
extern int n_reg_locks;

uint64
sys_lockstat_ctl(void)
{
  int cmd;
  argint(0, &cmd);

  if (cmd == 1) { // RESET
    for (int i = 0; i < n_reg_locks; i++) {
      struct spinlock *lk = lock_registry[i];
      if (lk) {
        __atomic_store_n(&lk->acquisitions, 0, __ATOMIC_RELAXED);
        __atomic_store_n(&lk->contended_acquisitions, 0, __ATOMIC_RELAXED);
        __atomic_store_n(&lk->failed_attempts, 0, __ATOMIC_RELAXED);
      }
    }
    return 0;
  }
  return -1;
}
