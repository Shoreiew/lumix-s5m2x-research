// SPDX-License-Identifier: GPL-2.0
/*
 * Open-source reconstruction of iefwcpuicsmdrv.ko for DC-S5M2X (SC2006B / M20V)
 * Reconstructed from factory iefwcpuicsmdrv.ko (major 124 / 0x7c).
 *
 * Verified hardware & shared-memory contract with RTOS (T-Kernel S-EL1):
 *   - Cross-core spinlock page : PA 0x4_00040000 (size 0xAC0), lock word at +0x280
 *     Uses ARM64 ldxr/stxr + dc ivac/civac + wfe/sev with IRQ/FIQ masked.
 *   - ICSM control & pool area : PA 0x4_00102000 (size 0x2000)
 *     Header (+0x00): u16 magic=0x10C0, u8 rsv=0, u8 state(1/2/3), u32 total_size
 *     Pools  (+0x08): 2 pools:
 *       Pool 0: base PA 0x4_00103000, blk_size 0x200 (512B), count 8
 *       Pool 1: base PA 0x4_00104000, blk_size 0x200 (512B), count 8
 *   - IOCTLs:
 *       0x40085D03: set per-pool wait timeout { u16 id; u16 pad; s32 timeout_ms; }
 *       0xC0205D01: allocate block (32 B struct icsm_blk)
 *       0x40205D02: free block (32 B struct icsm_blk)
 *
 * Compatible with Linux 4.19 LTS, 5.10 LTS, and 6.6 LTS.
 */

#include <linux/module.h>
#include <linux/fs.h>
#include <linux/cdev.h>
#include <linux/io.h>
#include <linux/uaccess.h>
#include <linux/sched.h>
#include <linux/jiffies.h>
#include <linux/version.h>

#define ICSM_MAJOR_DEFAULT	124
#define ICSM_DEV_NAME		"icsm"
#define ICSM_NUM_POOLS		2

#define ICSM_LOCK_PA		0x400040000ULL
#define ICSM_LOCK_SIZE		0xAC0UL
#define ICSM_LOCK_OFF		0x280UL

#define ICSM_CTRL_PA		0x400102000ULL
#define ICSM_CTRL_SIZE		0x2000UL
#define ICSM_MAGIC		0x10C0

#define ICSM_IOC_GET_BLOCK	0xC0205D01U
#define ICSM_IOC_FREE_BLOCK	0x40205D02U
#define ICSM_IOC_SET_TIMEOUT	0x40085D03U

struct icsm_timeout_req {
	u16 id;
	u16 pad;
	s32 timeout_ms;
};

struct icsm_blk {
	u16 id;
	u16 pad[3];
	u64 pa;
	u32 len;
	u32 dir;
	u64 va;
};

struct icsm_pool_hdr {
	u64 base_pa;
	u32 blk_size;
	u32 num_blks;
	u32 bitmap[]; /* bit=0 free, bit=1 allocated */
};

static int icsm_major = ICSM_MAJOR_DEFAULT;
module_param(icsm_major, int, 0444);

static struct cdev icsm_cdev;
static dev_t icsm_devno;
static void __iomem *icsm_ctrl_va;
static void __iomem *icsm_lock_va;
static s32 icsm_timeout[ICSM_NUM_POOLS];

static const struct {
	u64 base_pa;
	u32 blk_size;
	u32 num_blks;
} icsm_default_pools[ICSM_NUM_POOLS] = {
	{ 0x400103000ULL, 0x200, 8 },
	{ 0x400104000ULL, 0x200, 8 },
};

static inline unsigned long icsm_hw_spin_lock(void)
{
	void *addr = (void __force *)((u8 __iomem *)icsm_lock_va + ICSM_LOCK_OFF);
	unsigned long daif;
	u32 tmp, one = 1;

	asm volatile(
		"mrs %0, daif\n"
		"msr daifset, #2\n"
		"1:\n"
		"msr daifset, #1\n"
		"isb\n"
		"dc ivac, %2\n"
		"ldxr %w1, [%2]\n"
		"cbnz %w1, 2f\n"
		"stxr %w1, %w3, [%2]\n"
		"dc civac, %2\n"
		"msr daifclr, #1\n"
		"cbnz %w1, 1b\n"
		"b 3f\n"
		"2:\n"
		"msr daifclr, #1\n"
		"wfe\n"
		"b 1b\n"
		"3:\n"
		: "=&r"(daif), "=&r"(tmp)
		: "r"(addr), "r"(one)
		: "memory");

	return daif;
}

static inline void icsm_hw_spin_unlock(unsigned long daif)
{
	void *addr = (void __force *)((u8 __iomem *)icsm_lock_va + ICSM_LOCK_OFF);
	u32 zero = 0;

	asm volatile(
		"dmb sy\n"
		"str %w1, [%0]\n"
		"dc civac, %0\n"
		"dsb sy\n"
		"sev\n"
		"msr daif, %2\n"
		:
		: "r"(addr), "r"(zero), "r"(daif & 0x3c0)
		: "memory");
}

static struct icsm_pool_hdr *icsm_get_pool(u16 id)
{
	u8 *p = (u8 __force *)icsm_ctrl_va + 8;
	u16 i;

	for (i = 0; i < id; i++) {
		struct icsm_pool_hdr *h = (struct icsm_pool_hdr *)p;
		s32 words = ((s32)(h->num_blks - 1) / 32 + 2) & ~1;
		p += 0x10 + (words * 4);
	}
	return (struct icsm_pool_hdr *)p;
}

static void icsm_hw_init(void)
{
	unsigned long daif;
	u8 *hdr = (u8 __force *)icsm_ctrl_va;
	u8 state;

	daif = icsm_hw_spin_lock();
	state = hdr[3];
	/* If not yet initialized by RTOS/Linux (state not in 1..3), populate pools */
	if ((u8)(state - 1) > 2) {
		u8 *p = hdr + 8;
		int i;

		hdr[3] = 1;
		for (i = 0; i < ICSM_NUM_POOLS; i++) {
			struct icsm_pool_hdr *h = (struct icsm_pool_hdr *)p;
			u32 n = icsm_default_pools[i].num_blks;
			s32 words = ((s32)(n - 1) / 32 + 2) & ~1;
			u32 b, w = ~0U;

			h->base_pa = icsm_default_pools[i].base_pa;
			h->blk_size = icsm_default_pools[i].blk_size;
			h->num_blks = n;
			for (b = 0; b < n; b++) {
				w &= ~(1U << (b & 31));
				if ((b & 31) == 31 || b == n - 1) {
					h->bitmap[b >> 5] = w;
					w = ~0U;
				}
			}
			p += 0x10 + (words * 4);
		}
		*(u32 *)(hdr + 4) = (u32)(p - hdr);
		*(u16 *)(hdr + 0) = ICSM_MAGIC;
		hdr[2] = 0;
	}
	icsm_hw_spin_unlock(daif);
}

static int icsm_core_get_block(u16 id, s32 timeout_ms, struct icsm_blk *blk)
{
	struct icsm_pool_hdr *pool;
	s32 rem = timeout_ms;

	if (id >= ICSM_NUM_POOLS || timeout_ms < -1)
		return -EINVAL;

	pool = icsm_get_pool(id);
	for (;;) {
		unsigned long daif = icsm_hw_spin_lock();
		s32 words = ((s32)(pool->num_blks - 1) / 32) + 1;
		s32 w;

		for (w = 0; w < words; w++) {
			u32 v = pool->bitmap[w];
			if (v != ~0U) {
				u32 bit;
				for (bit = 0; bit < 32; bit++) {
					if (!(v & (1U << bit))) {
						u32 idx = (w << 5) + bit;
						pool->bitmap[w] = v | (1U << bit);
						blk->id = id;
						blk->pa = pool->base_pa + (u64)idx * pool->blk_size;
						blk->len = pool->blk_size;
						icsm_hw_spin_unlock(daif);
						return 0;
					}
				}
			}
		}
		icsm_hw_spin_unlock(daif);

		if (timeout_ms == 0)
			return -ENOMEM;
		if (timeout_ms != -1) {
			if (rem <= 0)
				return -ENOMEM;
			rem -= jiffies_to_msecs(1);
		}
		set_current_state(TASK_INTERRUPTIBLE);
		schedule_timeout(1);
	}
}

static int icsm_core_free_block(const struct icsm_blk *blk)
{
	struct icsm_pool_hdr *pool;
	unsigned long daif;
	u64 idx;
	u32 word, bit, mask;
	int ret = 0;

	if (blk->id >= ICSM_NUM_POOLS || blk->len == 0)
		return -EINVAL;

	pool = icsm_get_pool(blk->id);
	daif = icsm_hw_spin_lock();
	idx = (blk->pa - pool->base_pa) / blk->len;
	word = (u32)(idx >> 5);
	bit = (u32)(idx & 31);
	mask = 1U << bit;
	if (!(pool->bitmap[word] & mask)) {
		ret = -EBUSY;
	} else {
		pool->bitmap[word] &= ~mask;
	}
	icsm_hw_spin_unlock(daif);
	return ret;
}

static long icsm_unlocked_ioctl(struct file *filp, unsigned int cmd, unsigned long arg)
{
	switch (cmd) {
	case ICSM_IOC_SET_TIMEOUT: {
		struct icsm_timeout_req req;
		if (copy_from_user(&req, (void __user *)arg, sizeof(req)))
			return -EFAULT;
		if (req.id >= ICSM_NUM_POOLS)
			return -EINVAL;
		icsm_timeout[req.id] = req.timeout_ms;
		return 0;
	}
	case ICSM_IOC_GET_BLOCK: {
		struct icsm_blk blk;
		int ret;
		if (copy_from_user(&blk, (void __user *)arg, sizeof(blk)))
			return -EFAULT;
		if (blk.id >= ICSM_NUM_POOLS)
			return -EINVAL;
		ret = icsm_core_get_block(blk.id, icsm_timeout[blk.id], &blk);
		if (ret)
			return ret;
		if (copy_to_user((void __user *)arg, &blk, sizeof(blk)))
			return -EFAULT;
		return 0;
	}
	case ICSM_IOC_FREE_BLOCK: {
		struct icsm_blk blk;
		if (copy_from_user(&blk, (void __user *)arg, sizeof(blk)))
			return -EFAULT;
		return icsm_core_free_block(&blk);
	}
	default:
		return -ENOTTY;
	}
}

static int icsm_open(struct inode *inode, struct file *filp) { return 0; }
static int icsm_release(struct inode *inode, struct file *filp) { return 0; }

static const struct file_operations icsm_fops = {
	.owner = THIS_MODULE,
	.open = icsm_open,
	.release = icsm_release,
	.unlocked_ioctl = icsm_unlocked_ioctl,
};

static int __init icsm_init(void)
{
	int ret;

	if (icsm_major) {
		icsm_devno = MKDEV(icsm_major, 0);
		ret = register_chrdev_region(icsm_devno, 1, ICSM_DEV_NAME);
	} else {
		ret = alloc_chrdev_region(&icsm_devno, 0, 1, ICSM_DEV_NAME);
		icsm_major = MAJOR(icsm_devno);
	}
	if (ret)
		return ret;

	cdev_init(&icsm_cdev, &icsm_fops);
	icsm_cdev.owner = THIS_MODULE;
	ret = cdev_add(&icsm_cdev, icsm_devno, 1);
	if (ret)
		goto err_unreg;

	icsm_lock_va = ioremap_cache(ICSM_LOCK_PA, ICSM_LOCK_SIZE);
	if (!icsm_lock_va) {
		ret = -ENOMEM;
		goto err_cdev;
	}

	icsm_ctrl_va = ioremap(ICSM_CTRL_PA, ICSM_CTRL_SIZE);
	if (!icsm_ctrl_va) {
		ret = -ENOMEM;
		goto err_lock;
	}

	icsm_hw_init();
	((u8 __force *)icsm_ctrl_va)[3] = 2;
	pr_info("icsm_oss: initialized (major=%d, ctrl=0x%llx, lock=0x%llx)\n",
		icsm_major, ICSM_CTRL_PA, ICSM_LOCK_PA);
	return 0;

err_lock:
	iounmap(icsm_lock_va);
err_cdev:
	cdev_del(&icsm_cdev);
err_unreg:
	unregister_chrdev_region(icsm_devno, 1);
	return ret;
}

static void __exit icsm_exit(void)
{
	if (icsm_ctrl_va)
		iounmap(icsm_ctrl_va);
	if (icsm_lock_va)
		iounmap(icsm_lock_va);
	cdev_del(&icsm_cdev);
	unregister_chrdev_region(icsm_devno, 1);
}

module_init(icsm_init);
module_exit(icsm_exit);

MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Open-source ICSM shared-memory driver for S5M2X (RTOS bridge)");
