struct spinlock {
  uint locked; // Is the lock held?

  // For debugging:
  char *name;      // Name of lock.
  struct cpu *cpu; // The cpu holding the lock.

  uint stat_seq;
  uint acquisitions;
  uint contended_acquisitions;
  uint failed_attempts;

  uint base_acq;
  uint base_cont;
  uint base_fail;
};
