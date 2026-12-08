#ifndef KERNEL_TYPES_H
#define KERNEL_TYPES_H

typedef unsigned int uint;
typedef unsigned short ushort;
typedef unsigned char uchar;

typedef unsigned char uint8;
typedef unsigned short uint16;
typedef unsigned int uint32;
typedef unsigned long uint64;

typedef uint64 pde_t;

#define LOCKSTAT_CTL_RESET   1
#define LOCKSTAT_CTL_CAP     2
#define LOCKSTAT_CTL_COUNT   3
#define LOCKSTAT_CTL_DROPPED 4
#define LOCKSTAT_CTL_ENABLE  5
#define LOCKSTAT_CTL_DISABLE 6
#define LOCKSTAT_CTL_STATUS  7

struct lockstat {
  uint id;
  char name[16];
  uint acquisitions;
  uint contended_acquisitions;
  uint failed_attempts;
};

#endif
