/* GFX50S II 2.12. Single validated linear full-size 4:2:2 buffer exclusively
 * between RESZ completion and the stock reader. No malloc, VFP, preview,
 * descriptor changes, external calls or storage I/O. Tile coordinates are
 * independent of the 64 bytes of padding. See oracle.c for the oracle. */
#include <stdint.h>
#include <stddef.h>
enum {
    MAXCOL=1032, ROWS=774, RAD=5, RING=11, OUTER=10, DEEP=21, HALF=MAXCOL/2, W=8256, H=6192, PITCH=16576,
    TX=172, TY=129, GROUPS=6, BUDGET=768, CX=(TX+7)/8, CY=(TY+7)/8, PEAKS=CX*CY
};
_Static_assert(48*TX==W && 48*TY==H && 8*MAXCOL==W && 8*ROWS==H, "geometry");
_Static_assert(PITCH==2*W+64 && (PITCH&63)==0 && (2*W&63)==0, "lines");
/* Reuse scoring masks for filtering after selection. Compute a row of
 * the output halo from the immutable light map on demand. */
typedef uint32_t Mask[TY][GROUPS];
struct workspace {
    Mask lit;
    uint32_t zone[GROUPS];
    union {
        Mask rank[5];
        struct {
            _Alignas(4) uint8_t power[RING*MAXCOL], tight[MAXCOL], broad[MAXCOL], out[2][MAXCOL+8];
        };
    };
    /* 1,636 B inside the same bounded 20 KiB pool. Rebuilt before use. */
    union {
        struct { uint32_t tone[193], factor[216]; };
        uint32_t peak[PEAKS];
    };
};
_Static_assert(TX==5*32+12 && RING==2*RAD+1 && RAD+1==48/8,"halo coverage");
typedef uint32_t __attribute__((__may_alias__)) word;
_Static_assert(DEEP==2*OUTER+1 && DEEP*HALF+512<=RING*MAXCOL && HALF%4==0 &&
               (OUTER+1)*8<=2*48,"packed history fits existing scratch and charged support");
static inline __attribute__((always_inline)) unsigned lo(unsigned x,unsigned d){return x>d?x-d:0;}
static inline __attribute__((always_inline)) unsigned clip(unsigned x,unsigned n){return x<n?x:n-1;}
/* Each source line is complete and 64 byte aligned. Only after the original
 * wait and exact mapping check. Do not invalidate mixed-ownership tails. */
static inline __attribute__((always_inline)) void invalidate_source(const uint8_t *src) {
    __asm__ volatile("dsb sy":::"memory");
    for(unsigned y=0;y<H;y++) {
        const uint8_t *row=src+y*PITCH;
        for(unsigned i=0;i<W*2;i+=64)
            __asm__ volatile("mcr p15,0,%0,c7,c6,1"::"r"(row+i):"memory");
    }
    __asm__ volatile("dsb sy":::"memory");
}
static inline __attribute__((always_inline)) void clean(uintptr_t a) {
    __asm__ volatile("mcr p15,0,%0,c7,c10,1"::"r"(a):"memory");
}
static inline __attribute__((always_inline)) unsigned over(unsigned a) {
    unsigned v;
    __asm__("uqsub8 %0,%1,%2":"=r"(v):"r"(a),"r"(0xffffd7d7u));
    return v;
}
static inline __attribute__((always_inline)) unsigned plus(unsigned word0,unsigned sum) {
    unsigned v;
    __asm__("usada8 %0,%1,%2,%3":"=r"(v):"r"(over(word0)),"r"(0u),"r"(sum));
    return v;
}
static inline __attribute__((always_inline)) void zeros(uint8_t *p,unsigned n) {
    volatile word *q=(volatile word *)p;
    for(unsigned i=0;i+1<n/4;i+=2) {q[i]=0;q[i+1]=0;}
    if((n/4)&1u)q[n/4-1]=0;
}
/* Look for Y>215 in pairs every fourth column and row. Alternate the
 * horizontal phase. A small glint between probes may be missed. All pixels
 * of every selected tile are examined in the final light extraction. */
static inline __attribute__((always_inline)) unsigned probe(const uint8_t *tile) {
    for(unsigned y=2;y<48;y+=4) {
        const word *q=(const word *)(tile+PITCH*y)+((y>>2)&1);
        unsigned a=over(q[0])|over(q[2])|over(q[4])|over(q[6]);
        unsigned b=over(q[8])|over(q[10])|over(q[12])|over(q[14]);
        unsigned c=over(q[16])|over(q[18])|over(q[20])|over(q[22]);
        if(a|b|c)return 1;
    }
    return 0;
}
/* USUB8 sets GE for SEL. Chroma lanes never enter either Y result. */
static inline __attribute__((always_inline)) unsigned rank_tile(const uint8_t *tile,unsigned tx,unsigned ty,unsigned *score,unsigned *bright,unsigned radius){
    unsigned mx=0,mn=~0u,energy=0;
    for(unsigned y=2;y<48;y+=4) {
        const word *q=(const word *)(tile+PITCH*y)+((y>>2)&1);
        for(unsigned x=0;x<24;x+=2){
            unsigned w=q[x],tmp;
            energy=plus(w,energy);
            __asm__("usub8 %0,%3,%1\n"
                    "sel %1,%3,%1\n"
                    "usub8 %0,%3,%2\n"
                    "sel %2,%2,%3"
                    :"=&r"(tmp),"+&r"(mx),"+&r"(mn):"r"(w):"cc");
        }
    }
    unsigned a=mx&255,b=(mx>>8)&255,hi=a>b?a:b;
    a=mn&255;b=(mn>>8)&255;unsigned low=a<b?a:b;
    /* 288 Y samples, max 40 per sample. The normalized score fits in
     * 16 bits even at a full 255-level edge. Give compact, high-contrast
     * sources precedence over a large field of uniformly clipped pixels. */
    *bright=energy>=radius*256;
    unsigned edge=low;
    if(low>=216){
        /* A clipped facade can end exactly at a tile boundary. Probe
         * the outside edge without crossing any image boundary. */
        if(tx){unsigned v=tile[24*PITCH-3]; if(v<edge)edge=v;}
        if(tx+1<TX){unsigned v=tile[24*PITCH+96]; if(v<edge)edge=v;}
        if(ty){unsigned v=*(tile+48-PITCH); if(v<edge)edge=v;}
        if(ty+1<TY){unsigned v=tile[48*PITCH+48]; if(v<edge)edge=v;}
    }
    *score=edge>=216?1:(energy*(hi+1-edge)+63)>>6;
    if(hi>=248 && low<175)return 0;
    if(hi>=238 && low<192)return 1;
    if(hi>=232 && low<206)return 2;
    return hi>=232?3:4;
}
static inline __attribute__((always_inline)) void ring_row(struct workspace *ws,unsigned ty,unsigned radius){
    unsigned last=0;
    for(unsigned i=0;i<GROUPS;i++){
        unsigned v=ws->lit[lo(ty,1)][i]|ws->lit[ty][i]|ws->lit[clip(ty+1,TY)][i];
        if(radius==2)v|=ws->lit[lo(ty,2)][i]|ws->lit[clip(ty+2,TY)][i];
        unsigned left=v<<31,next=v>>31,z=v|(v>>1)|(v<<1);
        if(radius==2){left|=v<<30;next|=v>>30;z|=(v<<2)|(v>>2);}
        if(i)ws->zone[i-1]|=left;
        ws->zone[i]=z|last;
        last=next;
    }
    ws->zone[5]&=0xfffu;
}
/* Encoding five independent tiers normally takes five one-hot planes.
 * Use the otherwise impossible intersection of planes 0/1 for tier 4.
 * Plane 4 is then free to mark sufficiently bright neighbouring tiles. */
static inline __attribute__((always_inline)) unsigned tier(const struct workspace *ws,unsigned r,unsigned y,unsigned g) {
    unsigned a=ws->rank[0][y][g],b=ws->rank[1][y][g];
    return r==0?(a&~b):r==1?(b&~a):r==4?(a&b):ws->rank[r][y][g];
}
/* When an entire tier does not fit, schedule spatially separated
 * sources and their immediate neighbours. The cost of admission is the
 * union of complete supports, including two 48 px rings for strong.
 * A 7x7 source window costs at most 121 tiles at that setting.
 * Score tie-breaking depends on the cell, not on the order in a scan. */
static inline __attribute__((always_inline)) unsigned clusters(struct workspace *ws,unsigned limit,unsigned used,unsigned radius) {
    /* Reuse one retired tier as an exact support map. Include the centre
     * unconditionally, but spend neighbouring support on real lamps rather
     * than isolated weak samples. A cutoff of 256 or 512 levels sums over 288 Y probes.
     * This reserves broad support for substantial neighbouring highlights. The winner is exempt, so dim peaks survive. */
    zeros((uint8_t *)ws->rank[1],sizeof(ws->rank[1]));
    /* If a small complete tier already fitted, count its support in used.
     * Overlap with its support can only make this upper bound conservative. */
    while(used+(radius==2?25:9)<=limit){
        unsigned best=0,at=0;
        for(unsigned i=0;i<PEAKS;i++){
            if(ws->peak[i]>best){best=ws->peak[i];at=i;}
        }
        if(!best)break;
        ws->peak[at]=0;
        unsigned key=best^(at*40503u),tx=key&255,ty=(key>>8)&255;
        if(ws->lit[ty][tx>>5]&(1u<<(tx&31)))continue;
        unsigned rad=radius==2?(used+121<=limit?3:used+81<=limit?2:used+49<=limit?1:0):
                               (used+81<=limit?3:used+49<=limit?2:used+25<=limit?1:0);
        /* Spend the second half on more independent sources. Full support
         * is still charged for every accepted source, including satellites. */
        if(radius==2 && used>limit/2 && rad>1)rad=1;
        for(unsigned y=lo(ty,rad);y<=clip(ty+rad,TY);y++)
        for(unsigned x=lo(tx,rad);x<=clip(tx+rad,TX);x++){
            unsigned bit=1u<<(x&31);
            if(x!=tx || y!=ty){
                if(!(ws->rank[4][y][x>>5]&bit)||(ws->lit[y][x>>5]&bit))continue;
            }
            ws->lit[y][x>>5]|=bit;
            for(unsigned j=lo(y,radius);j<=clip(y+radius,TY);j++)
            for(unsigned i=lo(x,radius);i<=clip(x+radius,TX);i++){
                unsigned mark=1u<<(i&31),*p=&ws->rank[1][j][i>>5];
                used+=!(*p&mark);
                *p|=mark;
            }
        }
    }
    return used;
}
static inline __attribute__((always_inline)) unsigned plan(const uint8_t *src,struct workspace *ws,unsigned radius) {
    unsigned counts[5]={0,0,0,0,0};
    zeros((uint8_t *)ws->peak,sizeof(ws->peak));
    zeros((uint8_t *)ws->rank,sizeof(ws->rank));
    zeros((uint8_t *)ws->lit,sizeof(ws->lit));
    for(unsigned ty=0;ty<TY;ty++)for(unsigned tx=0;tx<TX;tx++){
        const uint8_t *tile=src+48*ty*PITCH+96*tx;
        if(!probe(tile))continue;
        unsigned score,bright,r=rank_tile(tile,tx,ty,&score,&bright,radius);
        unsigned idx=(ty>>3)*CX+(tx>>3);
        unsigned key=(score<<16)|(((ty<<8|tx)^(idx*40503u))&65535u);
        if(key>ws->peak[idx])ws->peak[idx]=key;
        unsigned bit=1u<<(tx&31);
        if(r==4){
            ws->rank[0][ty][tx>>5]|=bit;
            ws->rank[1][ty][tx>>5]|=bit;
        }else ws->rank[r][ty][tx>>5]|=bit;
        if(bright)ws->rank[4][ty][tx>>5]|=bit;
        ++counts[r];
    }
    /* Accept whole tiers, including the entire support of every light.
     * Drop a tier before image writes if its union would exceed budget. */
    /* Reserve more CPU for scoring on crowded frames, never raise
     * the 768-tile cap. Rounding here always reduces the allowed work. */
    unsigned hits=counts[0]+counts[1]+counts[2]+counts[3]+counts[4];
    unsigned limit=hits>12000?224:hits>6000?448:hits>1800?608:BUDGET;
    unsigned accepted=0;
    for(unsigned r=0;r<5;r++){
        if(!counts[r])continue;
        if(counts[r]>limit)break;
        for(unsigned y=0;y<TY;y++)for(unsigned g=0;g<GROUPS;g++)
            ws->lit[y][g]|=tier(ws,r,y,g);
        unsigned cost=0;
        for(unsigned y=0;y<TY;y++){
            ring_row(ws,y,radius);
            for(unsigned g=0;g<GROUPS;g++){
                for(unsigned bits=ws->zone[g];bits;bits&=bits-1)cost++;
            }
        }
        if(cost>limit){
            for(unsigned y=0;y<TY;y++)for(unsigned g=0;g<GROUPS;g++)
                ws->lit[y][g]&=~tier(ws,r,y,g);
            break;
        }
        accepted=cost;
    }
    if(accepted<limit/2 && hits>0 && (!accepted || hits>limit))
        return clusters(ws,limit,accepted,radius);
    return accepted;
}
/* Every set bit was emitted for tx < 172, including the last partial word. */
#define FOR_TILES(mask,ty) \
    for(unsigned g=0;g<GROUPS;g++) \
    for(unsigned live=ws->mask[g] & (g<5?0xffffffffu:0xfffu);live;live&=live-1)
#define FIRST_CELL ((32*g+(unsigned)__builtin_ctz(live))*6)
static inline __attribute__((always_inline)) void read_row(const uint8_t *src,struct workspace *ws,unsigned j,unsigned wide) {
    uint8_t *dst=ws->power+(wide?(j%DEEP)*HALF:(j%RING)*MAXCOL);
    zeros(dst,wide?HALF:MAXCOL);
    /* Only the broad pass uses a pair of 4-bit emitters per byte.
     * Accumulate every Y before the one rounding at the source. */
    unsigned pending=0;
    for(unsigned g=0;g<GROUPS;g++)
    for(unsigned live=ws->lit[j/6][g];live;live&=live-1){
        unsigned first=FIRST_CELL;
        for(unsigned x=first;x<first+6;x++){
            unsigned sum=0;
            for(unsigned y=0;y<8;y++) {
                const word *q=(const word *)(src+PITCH*(8*j+y)+16*x);
                sum=plus(q[0],sum);sum=plus(q[1],sum);
                sum=plus(q[2],sum);sum=plus(q[3],sum);
            }
            unsigned value=(sum*255u+1280u)/2560u;
            if(!wide)dst[x]=(uint8_t)value;
            else {
                unsigned v=value>=12?(value+10)/18+1:(value!=0);
                if(x&1)dst[x>>1]=(uint8_t)(pending|(v<<4));else pending=v;
            }
        }
    }
}
/* Retain very small lights instead of rounding their energy down to zero.
 * Place a 512-byte packed decode table after the 21 source rows. */
typedef uint16_t __attribute__((__may_alias__)) pair16;
static inline __attribute__((always_inline)) unsigned light_code(unsigned i){
    return i==15?255:i>=2?18*i-19:i*6;
}
static inline __attribute__((always_inline)) void init_light_map(struct workspace *ws) {
    pair16 *table=(pair16 *)(ws->power+DEEP*HALF);
    for(unsigned i=0;i<256;i++)table[i]=(pair16)(light_code(i&15)|(light_code(i>>4)<<8));
}
/* Both packed 16-bit lanes stay below 65536: max 255 * 128 + 64.
 * The strong 21-tap sum is normalized by 128; near uses 1:2:1. */
static inline __attribute__((always_inline)) unsigned unpack2(const pair16 *table,unsigned v){
    unsigned z=table[v];
    return (z|(z<<8))&0x00ff00ffu;
}
static inline __attribute__((always_inline)) void blur_row(struct workspace *ws,unsigned j,unsigned wide) {
    const uint8_t *p[DEEP];
    uint8_t *n=ws->tight,*f=ws->broad,*dst=ws->out[j&1];
    zeros(n,MAXCOL);zeros(f,MAXCOL);zeros(dst,MAXCOL+8);
    if(wide) {
        for(unsigned i=0;i<DEEP;i++)
            p[i]=ws->power+(clip(lo(j+i,OUTER),ROWS)%DEEP)*HALF;
        FOR_TILES(zone,j/6) {
            unsigned first=FIRST_CELL>>1;
            for(unsigned x=first;x<first+3;x++){
#define V(i) unpack2((const pair16 *)(ws->power+DEEP*HALF),p[i][x])
#define VS(i) (V(10-(i))+V(10+(i)))
                unsigned near=(2*V(10)+VS(1))+0x00020002u;
                unsigned far=(16*V(10)+12*VS(1)+10*VS(2)+8*VS(3)+7*VS(4)+6*VS(5)
                         +5*VS(6)+3*VS(7)+2*VS(8)+2*VS(9)+VS(10))+0x00400040u;
#undef VS
#undef V
                n[x*2]=(uint8_t)(near>>2); n[x*2+1]=(uint8_t)(near>>18);
                f[x*2]=(uint8_t)(far>>7); f[x*2+1]=(uint8_t)(far>>23);
            }
        }
    } else {
    for(unsigned i=0;i<RING;i++)p[i]=ws->power+(clip(lo(j+i,RAD),ROWS)%RING)*MAXCOL;
    FOR_TILES(zone,j/6) {
        unsigned first=FIRST_CELL;
        for(unsigned x=first;x<first+6;x++) {
            unsigned sides=p[4][x]+p[6][x];
            n[x]=(sides+2*p[5][x]+2)>>2;
            f[x]=(14*p[5][x]+11*sides+8*(p[3][x]+p[7][x])
                 +5*(p[2][x]+p[8][x])+3*(p[1][x]+p[9][x])
                 +2*(p[0][x]+p[10][x])+36)/72;
        }
    }
    }
    FOR_TILES(zone,j/6) {
        unsigned first=FIRST_CELL;
        for(unsigned x=first;x<first+6;x++) {
            unsigned a=lo(x,1),b=clip(x+1,MAXCOL);
            unsigned near=(n[a]+2*n[x]+n[b]+2)>>2;
            unsigned far;
#define FP(i) (f[lo(x,(i))]+f[clip(x+(i),MAXCOL)])
            if(wide) far=(16*f[x]+12*FP(1)+10*FP(2)+8*FP(3)+7*FP(4)+6*FP(5)
                         +5*FP(6)+3*FP(7)+2*FP(8)+2*FP(9)+FP(10)+64)>>7;
#undef FP
            else far=(14*f[x]+11*(f[a]+f[b])+8*(f[lo(x,2)]+f[clip(x+2,MAXCOL)])
                        +5*(f[lo(x,3)]+f[clip(x+3,MAXCOL)])+3*(f[lo(x,4)]+f[clip(x+4,MAXCOL)])
                        +2*(f[lo(x,5)]+f[clip(x+5,MAXCOL)])+36)/72;
            /* Bend the outer lobe before interpolation; bound bright cores. */
            unsigned e=near+(wide?4:3)*far;
            dst[1+x]=(uint8_t)((e*1520u+510u)/(1020u+5*e));
        }
    }
    dst[0]=dst[1];dst[MAXCOL+1]=dst[MAXCOL];
}
/* At most four pairs. Each step consumes exactly one unsigned byte of
 * pulses. No loop-carried reads of altered chroma. C version in oracle.c.
 * "d" advances through a 16-byte aligned group, never into row padding. */
_Static_assert(offsetof(struct workspace,factor)-offsetof(struct workspace,tone)==772,"tone offsets");
static inline __attribute__((always_inline)) unsigned colour_four(word *d,unsigned pulses,const struct workspace *ws){
    unsigned dirty,pair,a,b,z,t;
    __asm__ volatile(
        "mov %[changed],#0\n"
        "1: ands %[t],%[pulses],#255\n"
        "beq 2f\n"
        "ldr %[p],[%[d]]\n"
        "uxtb %[a],%[p]\n"
        "ubfx %[b],%[p],#8,#8\n"
        "cmp %[a],%[b]\n"
        "movlo %[a],%[b]\n"
        "cmp %[a],#216\n"
        "bhs 2f\n"
        /* The brighter Y of this pair controls roll-off for both samples.
         * Read factor[0..215], round in Q23, clamp the table index. */
        "add %[a],%[table],%[a],lsl #2\n"
        "ldr %[a],[%[a],#772]\n"
        "mul %[t],%[a],%[t]\n"
        "add %[t],%[t],#0x400000\n"
        "lsrs %[t],%[t],#23\n"
        "beq 2f\n"
        "cmp %[t],#192\n"
        "movhi %[t],#192\n"
        "ldr %[t],[%[table],%[t],lsl #2]\n"
        /* Only receivers lose excess blue and negative Cr. Fade the
         * correction below t=32. Two 16-bit lanes fit 190*32+16 and
         * 128*32+16. No signed shifts or cross-channel carry. */
        /* lo = max(0, Cb - 128 + max(0, Cr - 128)/2)
         * hi = max(0, 128 - Cr). */
        "lsr %[a],%[p],#24\n"
        "cmp %[a],#128\n"
        "eor %[b],%[a],#255\n"
        "movlo %[a],#128\n"
        "lsr %[a],%[a],#1\n"
        "uxtab %[a],%[a],%[p],ror #16\n"
        "orr %[a],%[a],%[b],lsl #16\n"
        "movw %[b],#192\n"
        "movt %[b],#127\n"
        "uqsub16 %[a],%[a],%[b]\n"
        "ubfx %[z],%[t],#8,#8\n"
        "movw %[b],#16\n"
        "movt %[b],#16\n"
        "mla %[a],%[a],%[z],%[b]\n"
        /* Max Cb decrement 51+190, Cr increment 120+128.
         * Neither sum spills into its adjacent byte. */
        "ubfx %[b],%[a],#5,#8\n"
        "add %[b],%[t],%[b],lsl #16\n"
        "lsr %[a],%[a],#21\n"
        "add %[a],%[b],%[a],lsl #24\n"
        "and %[b],%[a],#0xff0000\n"
        "bic %[a],%[a],#0xff0000\n"
        "bfi %[a],%[a],#8,#8\n"
        "uqsub8 %[p],%[p],%[b]\n"
        "uqadd8 %[p],%[p],%[a]\n"
        "str %[p],[%[d]]\n"
        "mov %[changed],#1\n"
        "2: add %[d],%[d],#4\n"
        "lsrs %[pulses],%[pulses],#8\n"
        "bne 1b"
        :[d]"+&r"(d),[pulses]"+&r"(pulses),[changed]"=&r"(dirty),[p]"=&r"(pair),
         [a]"=&r"(a),[b]"=&r"(b),[z]"=&r"(z),[t]"=&r"(t)
        :[table]"r"(ws->tone):"cc","memory");
    return dirty;
}
/* Iterate left to right. Each active row is written in just one band.
 * Write back a changed cache line after its last pair, never in advance. */
static inline __attribute__((always_inline)) unsigned mix_band(uint8_t *src,struct workspace *ws,unsigned j) {
    const uint8_t *a=ws->out[(j?j-1:0)&1],*b=ws->out[clip(j,ROWS)&1];
    unsigned begin=lo(j*8,4),end=j==ROWS?H:j*8+4;
    uintptr_t last[8];
    for(unsigned i=0;i<8;i++)last[i]=0;
    FOR_TILES(zone,clip(j/6,TY)) {
        unsigned first=FIRST_CELL;
        for(unsigned k=first;k<first+6;k++) {
            if(!(a[k]|a[k+1]|a[k+2]|b[k]|b[k+1]|b[k+2]))continue;
            /* Horizontally interpolate pairs in parallel lanes. Between
             * neighbouring rows the vertical weights step by 2/16. The
             * first clamped half band has identical endpoints. The low
             * lane of each unsigned modular sum holds an exact 0..32704
             * result, so a signed step cannot contaminate the high lane. */
            unsigned a5=5*a[k+1],a7=7*a[k+1],b5=5*b[k+1],b7=7*b[k+1];
            unsigned ev0=(a5+3*a[k])|((a7+a[k+2])<<16);
            unsigned ev1=(b5+3*b[k])|((b7+b[k+2])<<16);
            unsigned od0=(a7+a[k])|((a5+3*a[k+2])<<16);
            unsigned od1=(b7+b[k])|((b5+3*b[k+2])<<16);
            unsigned ev=ev0*15+ev1+0x00400040u,evstep=2*(ev1-ev0);
            unsigned od=od0*15+od1+0x00400040u,odstep=2*(od1-od0);
            for(unsigned y=begin;y<end;y++,ev+=evstep,od+=odstep) {
                unsigned pulses=((ev>>7)&0x00ff00ffu)|((od<<1)&0xff00ff00u);
                uint8_t *p=src+PITCH*y+16*k;
                if(!pulses)continue;
                unsigned dirty=colour_four((word *)p,pulses,ws);
                /* A group of four 32-bit pairs starts aligned at 16 B, so
                 * it never straddles the 64 B cache line. */
                if(dirty){
                    uintptr_t line=(uintptr_t)p&~63u,prev=last[y-begin];
                    if(prev!=line){if(prev)clean(prev);last[y-begin]=line;}
                }
            }
        }
    }
    unsigned touched=0;
    for(unsigned i=0;i<8;i++)if(last[i]){clean(last[i]);touched=1;}
    return touched;
}
static inline __attribute__((always_inline)) int halo_sparse(uint8_t *src,unsigned strength,struct workspace *ws) {
    invalidate_source(src);
    unsigned wide=(strength==176);
    unsigned count=plan(src,ws,1+wide);
    if(count>BUDGET)return 1;
    if(!count)return 2;
    /* Cache exact Y increment, colour taper, Cb subtraction, Cr lift.
     * Factor is ceil(2^23 * capped gain / 9600), all integer.
     * Rounding up preserves half-way ties. Bias is <255/2^23, well below
     * one step (1/9600). 255*factor + 2^22 fits uint32_t even at 176. */
    for(unsigned t=0;t<=192;t++){
        unsigned z=t<32?t:32;
        ws->tone[t]=((t*3+8)>>4)|(z<<8)|(((t*17+32)>>6)<<16)|(((t*10+8)>>4)<<24);
    }
    for(unsigned p=0;p<216;p++) {
        unsigned w=p<=120?96:216-p;
        /* Strong only: red shoulder on light-coloured receivers. Still
         * preserve Y>=216 and both of the lighter settings exactly. */
        if(strength==176)w+=(w*(96-w)+48)/96;
        /* Never exceed the R21 dark-background lift. The R22 shoulder
         * fills the light surroundings of a source. Constrain its remote
         * tail on a dark background without a cut-off at a fixed radius. */
        unsigned amount=strength*w;
        if(amount>142u*96u)amount=142u*96u;
        ws->factor[p]=((amount<<16)+74)/75;
    }
    if(wide)init_light_map(ws);
    unsigned read=0,touched=0;
    for(unsigned j=0;j<=ROWS;j++) {
        if(j<ROWS){
            while(read<ROWS && read<=j+(wide?OUTER:RAD)){read_row(src,ws,read,wide);read++;}
            if(!(j%6))ring_row(ws,j/6,1+wide);
            blur_row(ws,j,wide);
        }
        touched|=mix_band(src,ws,j);
    }
    return touched?0:2;
}
