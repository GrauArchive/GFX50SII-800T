/* Entry is private to the full-size JPEG candidate. Single shutter, main image,
 * no preview / resized output / raw development. Require a correlated,
 * linear buffer descriptor. Real hardware format and ownership unverified.
 */
_Static_assert(sizeof(struct workspace) ==20252 && sizeof(struct workspace)<=0x5000, "workspace");
typedef struct {
    volatile uint32_t level, busy, applies, last_status;
} Control;
#define CTRL ((Control *)0x00895000u)
#define LAB_WS ((struct workspace*)0x00896000u)
/* Firmware maps the active output as seven identity supersections.
 * Only read the firmware L1 entries. Do not create or modify any mapping. */
static inline unsigned mapping_valid(void) {
    const volatile uint32_t *table=(const volatile uint32_t *)0x120800;
    for(unsigned j=0;j<98;j++)
        if(table[j]!=(0x20056c16u+((j>>4)<<24)))return 0;
    return 1;
}
static inline int enter(volatile uint32_t *lock) {
    unsigned cur,lost;
    __asm__ volatile ("ldrex %0,[%2]\n"
                      "cmp %0,#0\n"
                      "bne 1f\n"
                      "strex %1,%3,[%2]\n"
                      "b 2f\n"
                      "1: clrex\n"
                      "mov %1,#1\n"
                      "2: dmb ish\n"
                      : "=&r"(cur),"=&r"(lost):"r"(lock),"r"(1u):"memory","cc");
    return !lost;
}
static inline void leave(volatile uint32_t *lock) {
    __asm__ volatile("dmb ish":::"memory");
    *lock=0;
}
/* Fail closed to the exact full-size, padded source in the shot trace.
 * Never substitute a thumbnail, RAW buffer, or packed stride as a fallback.
 * Do not infer format from image dimensions alone. */
unsigned halation(const uint8_t *rec, const uint32_t *d) {
    const unsigned level=CTRL->level;
    if(!level || level>3 || !rec || !d || (uintptr_t)rec>0x3fff8000u ||
       (uintptr_t)rec<0x04300000u || ((uintptr_t)rec&3u))return 0;
    if((const uint8_t *)d!=rec+296 || rec[2272]!=6u) return 1;
    if((rec[2252]!=31 && (rec[2252]<33 || rec[2252]>36)) ||
       rec[2250]!=0 || (rec[3709]&4u) || rec[16859]!=0) return 2;
    const uintptr_t src=0x20000000u;
    const unsigned pitch=W*2+64,length=pitch*H;
    _Static_assert((W*2+64)*H==0x061e2400u, "source bytes");
    if(d[0]!=1 || d[1]!=src || d[2]!=src || d[3] || d[4]!=src || d[5] ||
       d[6]!=length || d[7]!=pitch || d[8]!=2*W || d[9]!=H ||
       d[10]!=0x01000002u || d[11]) return 3;
    if((uintptr_t)rec<src+length && (uintptr_t)rec+0x8000u>src)return 4;
    if(!mapping_valid())return 9;
    if(!enter(&CTRL->busy))return 6;
    const unsigned strength=level==1?28u:level==2?68u:176u;
    int rc=halo_sparse((uint8_t *)src,strength,LAB_WS);
    if(!rc) {
        __asm__ volatile("dsb sy":::"memory");
        CTRL->applies++;
    }
    CTRL->last_status=rc;
    leave(&CTRL->busy);
    return rc?7:8;
}
