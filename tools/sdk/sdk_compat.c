/* Compatibility shims for symbols the SDK libraries expect from parts of the SDK
 * we do not link (asm startup files, OS). The injected reader runs before the OS
 * is up, single-threaded and with no interrupt handlers installed, so the irq
 * guards are no-ops. Add here whatever else the linker reports. */

void sys_local_irq_disable(void)
{
}

void sys_local_irq_enable(void)
{
}

int sys_local_irq_disable_save(void)
{
    return 0;
}

void sys_local_irq_enable_restore(int state)
{
    (void)state;
}

/* the SDK's os layer normally provides these; our reader has no heap */
void *vm_malloc(int size)
{
    (void)size;
    return 0;
}

void vm_free(void *p)
{
    (void)p;
}

/* string helpers the SDK expects (mini_libc only provides mem* and strlen) */
int strcmp(const char *a, const char *b)
{
    while (*a && *a == *b) { a++; b++; }
    return (unsigned char)*a - (unsigned char)*b;
}

int strncmp(const char *a, const char *b, unsigned n)
{
    while (n && *a && *a == *b) { a++; b++; n--; }
    if (!n) return 0;
    return (unsigned char)*a - (unsigned char)*b;
}

char *strcpy(char *d, const char *s)
{
    char *r = d;
    while ((*d++ = *s++) != 0) { }
    return r;
}


/* lower-level irq guards used by spinlock.h */
int __local_irq_disable(void) { return 0; }
void __local_irq_enable(int state) { (void)state; }
int local_irq_disable(void) { return 0; }
void local_irq_enable(int state) { (void)state; }





/* assert plumbing: keeping config_asser 0 disables the SDK asserts */
const int config_asser = 0;

void cpu_assert_debug(void)
{
    for (;;) {
    }
}


/* ---- SDK build configuration constants ------------------------------------
 * Normally provided by apps/common/config/log_config/lib_system_config.c. Values
 * copied from there; the log tags below keep lib logging silent. */
const int SDFILE_VFS_REDUCE_ENABLE = 0;
const int VIRFAT_FLASH_ENABLE = 0;
const int FILT_0SIZE_ENABLE = 1;
const int FILE_TIME_HIDDEN_ENABLE = 0;
const int FILE_TIME_USER_DEFINE_ENABLE = 0;
const int FATFS_TIMESORT_TURN_ENABLE = 0;
const int FATFS_TIMESORT_NUM = 128;
const int FATFS_SUPPORT_OVERSECTOR_RW = 1;
const int FATFS_RW_MAX_CACHE = 32 * 1024;
const int FILE_AUTO_RENAME_NUM = 1;
const int FATFS_SUPPORT_WRITE_SAVE_MEANTIME = 0;
const int FATFS_SUPPORT_WRITE_CUTOFF = 1;
const int FATFS_GET_SPACE_USE_RAM = 0;
const int FATFS_FORMAT_USE_RAM = 0;
const int FILE_ALLOC_MODE = 1;
const int FS_SFN_COLLISION_CHECK = 0;
const int config_sdfile_ext_enable = 0;

const char log_tag_const_v_JLFS = 0;
const char log_tag_const_d_JLFS = 0;
const char log_tag_const_i_JLFS = 0;
const char log_tag_const_w_JLFS = 0;
const char log_tag_const_e_JLFS = 0;


char *strrchr(const char *s, int c)
{
    const char *last = 0;
    while (*s) {
        if (*s == (char)c) last = s;
        s++;
    }
    return (char *)(c ? last : s);
}

char *strchr(const char *s, int c)
{
    while (*s) {
        if (*s == (char)c) return (char *)s;
        s++;
    }
    return 0;
}


char *strcat(char *d, const char *s)
{
    char *r = d;
    while (*d) d++;
    while ((*d++ = *s++) != 0) { }
    return r;
}

char *strncat(char *d, const char *s, unsigned n)
{
    char *r = d;
    while (*d) d++;
    while (n-- && *s) *d++ = *s++;
    *d = 0;
    return r;
}

char *strncpy(char *d, const char *s, unsigned n)
{
    char *r = d;
    while (n && *s) { *d++ = *s++; n--; }
    while (n--) *d++ = 0;
    return r;
}

char *strstr(const char *h, const char *n)
{
    if (!*n) return (char *)h;
    for (; *h; h++) {
        const char *a = h, *b = n;
        while (*a && *b && *a == *b) { a++; b++; }
        if (!*b) return (char *)h;
    }
    return 0;
}

void *memmove(void *d, const void *s, unsigned n)
{
    unsigned char *dd = d;
    const unsigned char *ss = s;
    if (dd < ss) { while (n--) *dd++ = *ss++; }
    else { dd += n; ss += n; while (n--) *--dd = *--ss; }
    return d;
}


/* we never run inside an ISR in the reader */
int cpu_in_irq(void) { return 0; }
int cpu_in_isr(void) { return 0; }


int cpu_irq_disabled(void) { return 1; }
void os_enter_critical(void) { }
void os_exit_critical(void) { }

/* auto */
const char log_tag_const_e_CLOCK = 0;
const char log_tag_const_i_CLOCK = 0;


/* tick counter and an RF helper: only reachable from driver code we never call */
volatile unsigned int jiffies = 0;
void wf_set_phcom_cnt(int v) { (void)v; }

/* auto */
const char log_tag_const_e_PMU = 0;
const char log_tag_const_i_PMU = 0;

int syscfg_read(int id, void *buf, int len) { (void)id; (void)buf; (void)len; return -1; }

volatile int __local_irq_lock_cnt = 0;

/* auto */
const char log_tag_const_e_WKUP = 0;
const char log_tag_const_i_AUDIO_DAC = 0;
const char log_tag_const_i_WKUP = 0;

int syscfg_write(int id, const void *buf, int len) { (void)id; (void)buf; (void)len; return -1; }
int syscfg_read_sec(int id, void *buf, int len) { (void)id; (void)buf; (void)len; return -1; }
int syscfg_write_sec(int id, const void *buf, int len) { (void)id; (void)buf; (void)len; return -1; }

/* auto */
const char log_tag_const_e_AUDIO_DAC = 0;
const char log_tag_const_e_USB = 0;

/* auto */
const char log_tag_const_e_VM = 0;
const char log_tag_const_i_VM = 0;
