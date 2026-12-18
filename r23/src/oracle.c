/* Independent desktop specification. No ARM intrinsics, sparse masks, cache
 * operations, band scheduling or rolling storage. Read and process the entire
 * image, preserving non-visible padding. Compare with the actual ARM build. */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <assert.h>
enum {W=8256,H=6192,P=16576,X=W/8,Y=H/8,TX=W/48,TY=H/48};
static uint8_t buf[H][P], rank[TY][TX],area[TY][TX],grid[Y][X],v1[Y][X],v2[Y][X],fog[Y][X];
static int clip(int x,int n){return x<0?0:x>=n?n-1:x;}
static int L(int x,int y){return buf[y][x/2*4+x%2];}
typedef struct {int x,y; uint32_t weight;} Candidate;
static int by_score(const void *p,const void *q){
    uint32_t a=((const Candidate*)p)->weight,b=((const Candidate*)q)->weight;
    if(a!=b)return (b>a)-(b<a);
    /* The cell scan takes the first highest score. qsort does not
     * preserve order on ties: late6000 has two keys with tie=52999. */
    const Candidate *l=p,*r=q;
    return (l->x/8+22*(l->y/8))-(r->x/8+22*(r->y/8));
}
static int select_tiles(int R){
    Candidate top[22*17]={0};
    uint8_t strong[TY][TX]={0};
    int hits=0;
    for(int y=0;y<TY;y++)for(int x=0;x<TX;x++) {
        int hi=0,lo=255,energy=0;
        for(int i=2;i<48;i+=4)for(int j=0;j<48;j++){
            if((j%4)/2!=(i/4)%2)continue;
            int t=L(x*48+j,y*48+i);
            if(t>215)energy+=t-215;
            if(t>hi)hi=t;
            if(t<lo)lo=t;
        }
        if(hi<=215)continue;
        hits++;
        strong[y][x]=energy>=256*R;
        int near=lo;
        if(lo>=216) {
            int x0=x*48+24,y0=y*48+24;
            int t[]={L(clip(x0-25,W),y0),L(clip(x0+24,W),y0),L(x0,clip(y0-25,H)),L(x0,clip(y0+24,H))};
            for(int i=0;i<4;i++)if(t[i]<near)near=t[i];
        }
        uint32_t strength=near>=216?1:1+(energy*(hi-near+1)-1)/64;
        int cell=x/8+22*(y/8);
        uint32_t tie=(x+256*y)^(40503*cell%65536);
        uint32_t weight=strength*65536u+tie;
        if(weight>top[cell].weight)top[cell]=(Candidate){x,y,weight};
        rank[y][x]=(hi>=248&&lo<175)?1:(hi>=238&&lo<192)?2:(hi>=232&&lo<206)?3:hi>=232?4:5;
    }
    int budget=(hits<=1800?768:hits<=6000?608:hits<=12000?448:224);
    fprintf(stderr,"%d %d\n",hits,budget);
    int cutoff=0,accepted=0;
    for(int r=5;r>=1;r--){
        memset(area,0,sizeof area);
        int cost=0;
        for(int j=0;j<TY;j++)for(int i=0;i<TX;i++){
            if(!rank[j][i]||rank[j][i]>r)continue;
            for(int y=j-R;y<=j+R;y++)for(int x=i-R;x<=i+R;x++){
                if(y>=0&&y<TY&&x>=0&&x<TX&&!area[y][x]){area[y][x]=1;cost++;}
            }
        }
        if(cost<=budget){cutoff=r;accepted=cost;break;}
    }
    if(!hits || accepted>=budget/2 || (accepted && hits<=budget))return cutoff;
    qsort(top,22*17,sizeof(Candidate),by_score);
    uint8_t take[TY][TX]={0};
    for(int y=0;y<TY;y++)for(int x=0;x<TX;x++)
        take[y][x]=(rank[y][x]!=0 && rank[y][x]<=cutoff);
    memset(area,0,sizeof area);
    int room=budget-accepted;
    for(int t=0;t<22*17&&room>=(2*R+1)*(2*R+1);t++){
        if(!top[t].weight)break;
        int cx=top[t].x,cy=top[t].y;
        if(take[cy][cx])continue;
        int side=room<(2*R+3)*(2*R+3)?0:room<(2*R+5)*(2*R+5)?1:room<(2*R+7)*(2*R+7)?2:3;
        if(R==2 && room*2<budget && side>1)side=1;
        for(int dy=-side;dy<=side;dy++)for(int dx=-side;dx<=side;dx++){
            int x=cx+dx,y=cy+dy;
            if(x<0||x>=TX||y<0||y>=TY||!rank[y][x]||take[y][x])continue;
            if((dx||dy)&&!strong[y][x])continue;
            take[y][x]=1;
            for(int oy=-R;oy<=R;oy++)for(int ox=-R;ox<=R;ox++){
                uint8_t *f=&area[clip(y+oy,TY)][clip(x+ox,TX)];
                if(!*f){(*f)++;room--;}
            }
        }
        assert(room>=0);
    }
    memcpy(rank,take,sizeof take);
    return 1;
}
static int blur(int a,int b,int hori,int near,int wide){
    const int w[11]={16,12,10,8,7,6,5,3,2,2,1};
    const int k[6]={14,11,8,5,3,2};
    int sum=0;
    int rad=wide&&!near?10:5;
    for(int i=-rad;i<=rad;i++){
        int j=clip(a+(hori?0:i),Y),x=clip(b+(hori?i:0),X);
        int z=hori?(near?v1[j][x]:v2[j][x]):grid[j][x];
        sum+=z*(near?(abs(i)<=1?2-abs(i):0):wide?w[abs(i)]:k[abs(i)]);
    }
    return near?(sum+2)/4:wide?(sum+64)/128:(sum+36)/72;
}
static int sample(int y,int x){return fog[clip(y,Y)][clip(x,X)];}
static void apply(int strength){
    int wide=strength==176;
    int r=select_tiles(1+wide);
    for(int i=0;i<Y;i++)for(int j=0;j<X;j++){
        if(!rank[i/6][j/6]||rank[i/6][j/6]>r)continue;
        int q=0;
        for(int y=i*8;y<i*8+8;y++)for(int x=j*8;x<j*8+8;x++){
            int z=L(x,y);if(z>215)q+=z-215;
        }
        int v=(q*255+1280)/2560;
        static const unsigned qp[16]={0,6,17,35,53,71,89,107,125,143,161,179,197,215,233,255};
        int bin=v>0;
        for(int t=2;t<16;t++)bin+=v>=(t==2?12:18*t-28);
        grid[i][j]=wide?(int)qp[bin]:v;
    }
    for(int i=0;i<Y;i++)for(int j=0;j<X;j++){
        v1[i][j]=blur(i,j,0,1,wide);v2[i][j]=blur(i,j,0,0,wide);
    }
    for(int i=0;i<Y;i++)for(int j=0;j<X;j++){
        int e=blur(i,j,1,1,wide)+(wide?4:3)*blur(i,j,1,0,wide);
        fog[i][j]=(1520*e+510)/(1020+5*e);
    }
    for(int y=0;y<H;y++)for(int x=0;x<W;x+=2){
        int j=(2*y+9)/16-1,i=(x+5)/8-1;
        int dy=(2*y+9)%16,dx=(x+5)%8;
        int val=(sample(j,i)*(8-dx)*(16-dy)+sample(j,i+1)*dx*(16-dy)
              +sample(j+1,i)*(8-dx)*dy+sample(j+1,i+1)*dx*dy+64)/128;
        uint8_t *p=&buf[y][x*2];
        int peak=p[0]>p[1]?p[0]:p[1];
        int alpha=clip(216-peak,97);
        if(strength==176)alpha+=((96-alpha)*alpha+48)/96;
        int gain=clip(strength*alpha,142*96+1);
        int t=clip((val*gain+4800)/9600,193);
        int cb=p[2]-128,cr=p[3]-128;
        int z=clip(t*4,129);
        int lift=(t*3+8)>>4;
        p[0]+=lift;p[1]+=lift;
        int excess=clip(cb+(cr>0?cr/2:0),192);
        p[2]=clip(p[2]-((t*17+32)>>6)-(excess*z+64)/128,256);
        p[3]=clip(p[3]+((t*10+8)>>4)+(cr<0?(-cr*z+64)/128:0),256);
    }
}
int main(int argc, char **argv) {
    if (argc != 2) return 2;
    int strength;
    if (!strcmp(argv[1], "0")) strength = 0;
    else if (!strcmp(argv[1], "28")) strength = 28;
    else if (!strcmp(argv[1], "68")) strength = 68;
    else if (!strcmp(argv[1], "176")) strength = 176;
    else return 2;
    if (fread(buf, 1, sizeof buf, stdin) != sizeof buf) return 3;
    if (fgetc(stdin) != EOF || ferror(stdin)) return 3;
    apply(strength);
    if (fwrite(buf, 1, sizeof buf, stdout) != sizeof buf || fflush(stdout)) return 4;
    return 0;
}
