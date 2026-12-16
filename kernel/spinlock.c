// Mutual exclusion spin locks.

#include "types.h"
#include "param.h"
#include "memlayout.h"
#include "spinlock.h"
#include "riscv.h"
#include "proc.h"
#include "defs.h"

#ifndef LOCKSTAT_NO_INST

// Lock registry capacity: accommodates 155 static kernel/sleeplocks
// plus dynamic pipe locks while remaining small enough to test overflow.
#define MAX_REG_LOCKS 192

struct lock_slot {
  struct spinlock *lk;
  uint id;
};

static struct lock_slot lock_registry[MAX_REG_LOCKS];
static uint reg_lock = 0;
static uint next_lock_id = 1;
static int reg_active_count = 0;
static int reg_overflow_count = 0;
static int lockstat_enabled = 1;

// Internal raw lock protecting lock_registry without recursive instrumentation.
static void
reg_acquire(void)
{
  push_off();
  while (__sync_lock_test_and_set(&reg_lock, 1) != 0)
    ;
  __sync_synchronize();
}

static void
reg_release(void)
{
  __atomic_store_n(&reg_lock, 0, __ATOMIC_RELEASE);
  pop_off();
}

static uint
alloc_lock_id(void)
{
  uint id = next_lock_id++;
  if (id == 0)
    id = next_lock_id++;
  return id;
}

static void
read_raw_counters(struct spinlock *lk, uint *acq, uint *cont, uint *fail)
{
  uint s1, s2;
  do {
    s1 = __atomic_load_n(&lk->stat_seq, __ATOMIC_ACQUIRE);
    if (s1 & 1)
      continue;
    *acq = __atomic_load_n(&lk->acquisitions, __ATOMIC_RELAXED);
    *cont = __atomic_load_n(&lk->contended_acquisitions, __ATOMIC_RELAXED);
    *fail = __atomic_load_n(&lk->failed_attempts, __ATOMIC_RELAXED);
    __atomic_thread_fence(__ATOMIC_ACQUIRE);
    s2 = __atomic_load_n(&lk->stat_seq, __ATOMIC_RELAXED);
  } while (s1 != s2 || (s1 & 1));
}

void
initlock(struct spinlock *lk, char *name)
{
  lk->name = name;
  lk->locked = 0;
  lk->cpu = 0;

  reg_acquire();
  __atomic_store_n(&lk->stat_seq, 0, __ATOMIC_RELAXED);
  __atomic_store_n(&lk->acquisitions, 0, __ATOMIC_RELAXED);
  __atomic_store_n(&lk->contended_acquisitions, 0, __ATOMIC_RELAXED);
  __atomic_store_n(&lk->failed_attempts, 0, __ATOMIC_RELAXED);
  lk->base_acq = 0;
  lk->base_cont = 0;
  lk->base_fail = 0;

  int free_idx = -1;
  for (int i = 0; i < MAX_REG_LOCKS; i++) {
    if (lock_registry[i].lk == lk) {
      if (lock_registry[i].id == 0)
        lock_registry[i].id = alloc_lock_id();
      reg_release();
      return;
    }
    if (free_idx < 0 && lock_registry[i].lk == 0)
      free_idx = i;
  }

  if (free_idx >= 0) {
    lock_registry[free_idx].lk = lk;
    lock_registry[free_idx].id = alloc_lock_id();
    reg_active_count++;
  } else {
    reg_overflow_count++;
  }
  reg_release();
}

void
unregister_lock(struct spinlock *lk)
{
  reg_acquire();
  for (int i = 0; i < MAX_REG_LOCKS; i++) {
    if (lock_registry[i].lk == lk) {
      lock_registry[i].lk = 0;
      lock_registry[i].id = 0;
      if (reg_active_count > 0)
        reg_active_count--;
      break;
    }
  }
  reg_release();
}

int
lockstat_read_chunk(int *cursor, struct lockstat *out, int want)
{
  int got = 0;

  if (want <= 0 || *cursor < 0)
    return 0;

  reg_acquire();
  int i;
  for (i = *cursor; i < MAX_REG_LOCKS && got < want; i++) {
    struct spinlock *lk = lock_registry[i].lk;
    if (lk == 0)
      continue;

    uint acq, cont, fail;
    read_raw_counters(lk, &acq, &cont, &fail);

    uint da = acq - lk->base_acq;
    if (da > 0) {
      uint dc = cont - lk->base_cont;
      uint df = fail - lk->base_fail;
      out[got].id = lock_registry[i].id;
      safestrcpy(out[got].name, lk->name ? lk->name : "unnamed",
                 sizeof(out[got].name));
      out[got].acquisitions = da;
      out[got].contended_acquisitions = dc;
      out[got].failed_attempts = df;
      got++;
    }
  }
  *cursor = i;
  reg_release();

  return got;
}

void
lockstat_reset(void)
{
  reg_acquire();
  for (int i = 0; i < MAX_REG_LOCKS; i++) {
    struct spinlock *lk = lock_registry[i].lk;
    if (lk == 0)
      continue;
    uint acq, cont, fail;
    read_raw_counters(lk, &acq, &cont, &fail);
    lk->base_acq = acq;
    lk->base_cont = cont;
    lk->base_fail = fail;
  }
  reg_release();
}

int
lockstat_cap(void)
{
  return MAX_REG_LOCKS;
}

int
lockstat_count(void)
{
  reg_acquire();
  int c = reg_active_count;
  reg_release();
  return c;
}

int
lockstat_dropped(void)
{
  reg_acquire();
  int d = reg_overflow_count;
  reg_release();
  return d;
}

int
lockstat_set_enabled(int enabled)
{
  __atomic_store_n(&lockstat_enabled, enabled ? 1 : 0, __ATOMIC_SEQ_CST);
  return 0;
}

int
lockstat_is_enabled(void)
{
  return __atomic_load_n(&lockstat_enabled, __ATOMIC_ACQUIRE);
}

#else

void
initlock(struct spinlock *lk, char *name)
{
  lk->name = name;
  lk->locked = 0;
  lk->cpu = 0;
}

void
unregister_lock(struct spinlock *lk)
{
  (void)lk;
}

int
lockstat_read_chunk(int *cursor, struct lockstat *out, int want)
{
  (void)cursor;
  (void)out;
  (void)want;
  return 0;
}

void
lockstat_reset(void)
{
}

int
lockstat_cap(void)
{
  return 0;
}

int
lockstat_count(void)
{
  return 0;
}

int
lockstat_dropped(void)
{
  return 0;
}

int
lockstat_set_enabled(int enabled)
{
  return enabled ? -1 : 0;
}

int
lockstat_is_enabled(void)
{
  return 0;
}

#endif

// Acquire the lock.
// Loops (spins) until the lock is acquired.
void
acquire(struct spinlock *lk)
{
  push_off(); // disable interrupts to avoid deadlock.
  if (holding(lk))
    panic("acquire");

#ifdef LOCKSTAT_NO_INST
  while (__sync_lock_test_and_set(&lk->locked, 1) != 0)
    ;
  __sync_synchronize();
#else
  int track = __atomic_load_n(&lockstat_enabled, __ATOMIC_RELAXED);
  int contended = 0;
  uint spins = 0;

  // Spin locally without touching shared counters until ownership is acquired.
  while (__sync_lock_test_and_set(&lk->locked, 1) != 0) {
    if (track) {
      spins++;
      contended = 1;
    }
  }

  // Tell the C compiler and the processor to not move loads or stores...
  __sync_synchronize();

  if (track) {
    // Only the lock holder writes stat_seq and raw counters; fence orders
    // odd seq publication before counter stores for concurrent snapshot readers.
    uint seq = __atomic_load_n(&lk->stat_seq, __ATOMIC_RELAXED);
    __atomic_store_n(&lk->stat_seq, seq + 1, __ATOMIC_SEQ_CST);
    __atomic_store_n(&lk->acquisitions, lk->acquisitions + 1, __ATOMIC_RELAXED);
    if (contended) {
      __atomic_store_n(&lk->contended_acquisitions,
                       lk->contended_acquisitions + 1, __ATOMIC_RELAXED);
      __atomic_store_n(&lk->failed_attempts, lk->failed_attempts + spins,
                       __ATOMIC_RELAXED);
    }
    __atomic_store_n(&lk->stat_seq, seq + 2, __ATOMIC_RELEASE);
  }
#endif

  lk->cpu = mycpu();
}

// Release the lock.
void
release(struct spinlock *lk)
{
  if (!holding(lk))
    panic("release");

  lk->cpu = 0;

  // Release the lock, equivalent to lk->locked = 0.
  //
  // This code doesn't use a C assignment, since the C standard
  // implies that an assignment might be implemented with
  // multiple store instructions.
  //
  // On RISC-V, __atomic_store_n turns into a single atomic store:
  //   s1 = &lk->locked
  //   fence rw,w
  //   sw zero,0(s1)
  //
  // The __ATOMIC_RELEASE argument to __atomic_store_n tells the
  // the C compiler and the CPU to not move loads or stores past
  // this point, to ensure that all the stores in the critical
  // section are visible to other CPUs before the lock is released,
  // and that loads in the critical section occur strictly before
  // the lock is released.
  //
  // On RISC-V, this generates a fence instruction before the store:
  //   fence rw,w
  __atomic_store_n(&lk->locked, 0, __ATOMIC_RELEASE);

  pop_off();
}

// Check whether this cpu is holding the lock.
// Interrupts must be off.
int
holding(struct spinlock *lk)
{
  int r;
  r = (lk->locked && lk->cpu == mycpu());
  return r;
}

// push_off/pop_off are like intr_off()/intr_on() except that they are matched:
// it takes two pop_off()s to undo two push_off()s.  Also, if interrupts
// are initially off, then push_off, pop_off leaves them off.

void
push_off(void)
{
  // disable interrupts to prevent an involuntary context
  // switch while using mycpu().
  uint64 flags = rc_sstatus(SSTATUS_SIE);
  int old = !!(flags & SSTATUS_SIE);

  if (mycpu()->noff == 0)
    mycpu()->intena = old;
  mycpu()->noff += 1;
}

void
pop_off(void)
{
  struct cpu *c = mycpu();
  if (intr_get())
    panic("pop_off - interruptible");
  if (c->noff < 1)
    panic("pop_off");
  c->noff -= 1;
  if (c->noff == 0 && c->intena)
    intr_on();
}

void
printlockstat(struct spinlock *lk)
{
#ifdef LOCKSTAT_NO_INST
  printk("lock %s: instrumentation disabled\n", lk->name);
#else
  uint acq, cont, fail;
  read_raw_counters(lk, &acq, &cont, &fail);
  printk("lock %s: acquires=%u contended=%u failed=%u\n", lk->name, acq, cont,
         fail);
#endif
}

extern struct spinlock wait_lock;
extern struct spinlock pid_lock;
extern struct {
  struct spinlock lock;
} kmem;
extern struct proc proc[];

void
printalllockstat(void)
{
  printlockstat(&wait_lock);
  printlockstat(&pid_lock);
  printlockstat(&kmem.lock);
#ifndef LOCKSTAT_NO_INST
  for (int i = 0; i < NPROC; i++) {
    if (__atomic_load_n(&proc[i].lock.acquisitions, __ATOMIC_RELAXED) > 0)
      printlockstat(&proc[i].lock);
  }
#endif
}
