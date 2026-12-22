// SPDX-License-Identifier: GPL-2.0
/*
 * Open-source reconstruction of pvc_dfs_lock.ko for DC-S5M2X (SC2006B / M20V)
 * Verified 1:1 against factory pvc_dfs_lock.ko disassembly (4.19.124).
 * Compatible with Linux 4.19 LTS, 5.10 LTS, and 6.6 LTS.
 */

#include <linux/module.h>
#include <linux/mutex.h>

static DEFINE_MUTEX(pvc_dfs_mutex);

void pvc_dfs_lock(void)
{
	mutex_lock(&pvc_dfs_mutex);
}
EXPORT_SYMBOL(pvc_dfs_lock);

void pvc_dfs_unlock(void)
{
	mutex_unlock(&pvc_dfs_mutex);
}
EXPORT_SYMBOL(pvc_dfs_unlock);

static int __init pvc_dfs_lock_init(void)
{
	return 0;
}

static void __exit pvc_dfs_lock_exit(void)
{
}

module_init(pvc_dfs_lock_init);
module_exit(pvc_dfs_lock_exit);

MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Open-source pvc_dfs_lock mutex shim for S5M2X");
