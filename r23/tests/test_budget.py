"""Host-only planner regression. No dependencies beyond a C11 compiler and Python.
Use the production planner unchanged. Inject detected tile classes in place
of the two sensor-dependent sampling routines. These tests do not measure
optical detection, JPEG output, wall time, or the intensity of a visible halo.
"""
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
STUB = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
enum { N=TX*TY };
static uint8_t fake_frame[PITCH*H], registered[TY][TX], allowed[TY][TX], actual[TY][TX];
static unsigned order[N], scores[N], energies[N], seed=250517, total;
static unsigned next_u(void){
    seed ^= seed<<13;
    seed ^= seed>>17;
    seed ^= seed<<5;
    return seed;
}
#define probe(tile) ((void)(tile),registered[ty][tx])
static inline unsigned rank_tile(const uint8_t *ignored,unsigned x,unsigned y,unsigned *score,unsigned *bright,unsigned radius){
    (void)ignored; (void)radius;
    *score=scores[y*TX+x];
    *bright=energies[y*TX+x];
    return registered[y][x]-1u;
}
"""
MAIN = r"""
static struct workspace pool;
static void fail(unsigned n, const char *msg){
    fprintf(stderr,"test %u, detected %u, %s\n",total,n,msg);
    exit(1);
}
static void check_radius(unsigned n, int rad){
    ++total;
    unsigned upper=n>12000?224:n>6000?448:n>1800?608:768;
    unsigned reported=plan(fake_frame,&pool,(unsigned)rad);
    unsigned selected=0, support=0;
    memset(allowed,0,sizeof(allowed));
    memset(actual,0,sizeof(actual));
    for(int y=0;y<TY;++y){
        ring_row(&pool,(unsigned)y,(unsigned)rad);
        for(int g=0;g<GROUPS;++g){
            uint32_t a=pool.lit[y][g], b=pool.zone[g];
            if(g==GROUPS-1 && (a|b)>>(TX-32*(GROUPS-1)))fail(n,"bits beyond the last column");
            while(a){
                int x=32*g+__builtin_ctz(a);a&=a-1;
                if(!registered[y][x])fail(n,"selected a missing light");
                ++selected;
                for(int yy=y-rad;yy<=y+rad;++yy)for(int xx=x-rad;xx<=x+rad;++xx){
                    if((unsigned)yy>=TY||(unsigned)xx>=TX)continue;
                    if(!allowed[yy][xx])++support;
                    allowed[yy][xx]=1;
                }
            }
            while(b){
                int x=32*g+__builtin_ctz(b);b&=b-1;
                actual[y][x]=1;
            }
        }
    }
    if(!!selected!=!!n||selected>n||!!reported!=!!n)fail(n,"all lights lost, or phantom light");
    if(support>reported||reported>upper)fail(n,"work limit");
    if(n<=upper/(rad==2?25:9) && selected!=n)fail(n,"sparse lights lost");
    if(memcmp(allowed,actual,sizeof(actual)))fail(n,"support coverage mismatch");
}
static void check_one(unsigned n){
    check_radius(n,1);
    check_radius(n,2);
}
static void add(unsigned v, unsigned tier, unsigned merit, unsigned energy){
    registered[v/TX][v%TX]=(uint8_t)(1+tier);
    scores[v]=merit;
    energies[v]=energy;
}
int main(void){
    _Static_assert(N==22188 && sizeof(pool)==20252,"R23 geometry changed");
    for(unsigned i=0;i<N;++i)order[i]=i;
    for(unsigned i=N-1;i>0;--i){
        unsigned j=next_u()%(i+1), t=order[i];order[i]=order[j];order[j]=t;
    }
    /* One bright tier only. Grow a dispersed set one source at a time.
       This includes every possible number of admitted input candidates. */
    check_one(0);
    for(unsigned i=0;i<N;++i){
        add(order[i],0,8000,1);
        check_one(i+1);
    }
    memset(registered,0,sizeof(registered));
    for(unsigned i=0;i<N;++i){
        add(i,i%5,1+(i%46080),i&1);
        check_one(1);
        registered[i/TX][i%TX]=0;
    }
    unsigned boundary[]={0,1,2,24,25,48,49,80,81,85,86,223,224,225,447,448,449,
        607,608,609,767,768,769,1799,1800,1801,5999,6000,6001,11999,12000,12001,N-1,N};
    for(unsigned t=0;t<1024;++t){
        unsigned n=t<340?boundary[t%34]:next_u()%(N+1);
        memset(registered,0,sizeof(registered));
        unsigned start=next_u()%N;
        for(unsigned i=0;i<n;++i){
            unsigned j=(i+start)%N;
            unsigned tier_no=next_u()%5;
            unsigned grade=1+next_u()%46080;
            unsigned energy=next_u()&1;
            add(t&1?j:order[j],tier_no,grade,energy);
        }
        check_one(n);
    }
    printf("PASS: %u planner cases. Both radii. Densities 0..%u, %u single positions, 1024 mixtures.\n",total,N,N);
    return total==90802?0:1;
}
"""

def main():
    src=(ROOT/'src/sparse.c').read_text(encoding='utf-8')
    start='static inline __attribute__((always_inline)) '
    def part(a,b):
        return src[src.index(a) if a else 0:src.index(b)]
    code=(part(None,'/* Each source line')+
          part(start+'void zeros','/* Look for Y>215')+STUB+
          part(start+'void ring_row','/* Every set bit')+MAIN)
    with tempfile.TemporaryDirectory() as td:
        out=Path(td)/'planner'
        cmd=[os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Werror','-x','c','-','-o',str(out)]
        subprocess.run(cmd,input=code.encode(),check=True)
        subprocess.run([str(out)],check=True)
if __name__=='__main__':
    main()
