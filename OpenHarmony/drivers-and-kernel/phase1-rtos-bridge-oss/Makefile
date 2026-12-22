# Build open-source RTOS bridge modules against Linux 4.19.124 or 5.10 LTS
# Usage:
#   make ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- KDIR=~/e1p/src
#   make ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- KDIR=~/oh-k510/linux-5.10

obj-m += pvc_dfs_lock_oss.o
obj-m += iefwcpuicsmdrv_oss.o
obj-m += iefwcpuiccdrv_oss.o

KDIR ?= /lib/modules/$(shell uname -r)/build
PWD  := $(shell pwd)

all:
	$(MAKE) -C $(KDIR) M=$(PWD) modules

clean:
	$(MAKE) -C $(KDIR) M=$(PWD) clean
