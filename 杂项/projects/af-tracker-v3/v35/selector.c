/* AF Lab 3.5. Freestanding, single-stream, no allocation or image inference.
 * Each call takes a complete stable 516-byte snapshot. Buffers must be disjoint.
 * All public words are little-endian, 32 bit. Zero State at stream start. */
typedef unsigned int U;
typedef unsigned char Byte;
_Static_assert(sizeof(U)==4, "32-bit unsigned required");

typedef struct {
    U now, captured, flags, min_score, confirm, hold_ms, ttl_ms;
    U tap_x2, tap_y2, min_side, margin, max_gap;
} Input;
enum { SOURCE_A=1, PROTECT=2, TAP=4, RESET=8, SHOCK=16, BRIDGE=32, SPARSE=64, PREVIEW=128 };
enum { WAIT, TRACK, COAST };
enum { EMPTY, BAD, NOT_READY, REPEAT, REUSED_IMAGE, LATE, FILTERED, OUTSIDE,
       PENDING, ACQUIRED, MATCH, AMBIGUOUS, JUMP, MANUAL, TAP_MISS, OLD_TIME, GAP,
       RETURN_PENDING, RETURN_CONFIRMED, RETURN_CANCELLED, RETURN_PREVIEW, RETURN_SKIP };
typedef struct {
    U seen, seq, frame, stamp, mode, width, height, session;
    U hits, locked, last, cls, anchor_time;
    int x, y, vx, vy, w, h, anchor_x, anchor_y;   /* center Q8, speed Q8/ms */
    U reliable, uncertain, gap;
} State;
typedef struct { int index, cost; } Rank;
typedef struct {
    U state, reason, fresh, scanned, valid, weak, tiny, other, far, eligible;
    U hits, session, age, cls, x_q8, y_q8, w, h, reset;
    int chosen;
    Rank top[3];
    U reliable, uncertain;
} Result;
_Static_assert(sizeof(Input)==48 && sizeof(Result)==112 && sizeof(State)<=256,"ABI");

static int half(const Byte *p){ return p[0] | p[1]<<8; }
static U word(const Byte *p){ return (U)half(p) | ((U)half(p+2)<<16); }
static int forward(U now,U before){ U d=now-before; return d!=0 && d<0x80000000u; }
static int min(int x,int y){ return x<y?x:y; }
static int abs_i(int x){ return x<0?-x:x; }
static int bound(int v,int a,int b){ return v<a?a:v>b?b:v; }
static const Byte *entry(const Byte *b,int i){ return b+12+12*i; }
static int x2(const Byte *p){ return half(p+2)+half(p+6); }
static int y2(const Byte *p){ return half(p+4)+half(p+8); }
static void forget(State *s){ s->hits=0; s->locked=0; s->reliable=0; s->uncertain=0; s->gap=0; }
static void zero(void *p,U n){
    volatile Byte *w=p;
    for(U i=0;i<n;++i) w[i]=0;
}
/* Stable ties depend on actual measurements only. A slot is never an identity. */
static int before(const Byte *p,const Byte *q){
    if(p[10]!=q[10])return p[10]>q[10];
    if(p[0]!=q[0])return p[0]<q[0];
    for(int k=2;k<=8;k+=2)if(half(p+k)!=half(q+k))return half(p+k)<half(q+k);
    return 0;
}
static void insert(Result *r,const Byte *b,int i,int cost){
    int k=0;
    for(;k<3;k++){
        Rank t=r->top[k];
        if(t.index<0 || cost<t.cost || (cost==t.cost && before(entry(b,i),entry(b,t.index))))break;
    }
    if(k==3)return;
    for(int j=2;j>k;j--)r->top[j]=r->top[j-1];
    r->top[k]=(Rank){i,cost};
}
/* Use a longer displacement for speed than for position. This avoids turning a
 * one-pixel wobble into an abrupt reversal at the crossing. */
static void update(State *s,const Input *a,const Byte *p,int dt){
    int x=x2(p)*128, y=y2(p)*128;
    int w=half(p+6)-half(p+2),h=half(p+8)-half(p+4);
    if(!s->hits){
        s->x=s->anchor_x=x; s->y=s->anchor_y=y;
        s->w=w; s->h=h; s->vx=s->vy=0; s->anchor_time=a->captured;
    }else{
        int d=(int)(a->captured-s->anchor_time);
        if(d>=96){
            int vx=(x-s->anchor_x)/d, vy=(y-s->anchor_y)/d;
            int k=s->hits<=4 || d>=300?4:3;
            s->vx=bound(((4-k)*s->vx+k*vx)/4,-2048,2048);
            s->vy=bound(((4-k)*s->vy+k*vy)/4,-2048,2048);
            s->anchor_x=x; s->anchor_y=y; s->anchor_time=a->captured;
        }
        int px=s->x+s->vx*dt, py=s->y+s->vy*dt;
        int gain=dt>=100 || abs_i(x-px)>s->w*32 || abs_i(y-py)>s->h*32?7:4;
        s->x=bound(px+(x-px)*gain/8,0,(int)s->width*256);
        s->y=bound(py+(y-py)*gain/8,0,(int)s->height*256);
        s->w=(3*s->w+w+2)/4; s->h=(3*s->h+h+2)/4;
    }
    s->cls=p[0]; s->last=a->captured;
    if(s->hits<65535)++s->hits;
}

void af_step(State *s,const Byte *b,const Input *a,Result *r){
    zero(r,sizeof(*r)); r->chosen=-1;
    for(int j=0;j<3;j++)r->top[j].index=-1;
    int width=half(b+8),height=half(b+10),n=half(b+492);
    U seq=word(b), frame=word(b+4), mode=word(b+496);
    int tap=(a->flags&TAP)!=0;
    if(!width||!height||width>4096||height>4096||n>40 || a->now<a->captured ||
       !a->min_score||a->min_score>100||!a->confirm||a->confirm>8 ||
       a->hold_ms>1000||a->ttl_ms>500||a->min_side>128||a->margin>100||
       !a->max_gap||a->max_gap>1000 || (tap&&(a->tap_x2>2u*width||a->tap_y2>2u*height))){
        r->reason=BAD; return;
    }
    if(a->flags&RESET){ forget(s); r->reset=1; }
    U gap_limit=s->gap==1?220:a->max_gap;
    if(s->hits && a->now-s->last>(s->locked?a->hold_ms+400:gap_limit+a->ttl_ms))forget(s);
    if((a->flags&SOURCE_A) && b[512]!=1){ r->reason=NOT_READY; goto show; }
    if(s->seen){
        if(!forward(seq,s->seq)){ r->reason=REPEAT; goto show; }
        if(a->captured<=s->stamp){ r->reason=OLD_TIME; goto show; }
        if(s->width!=(U)width||s->height!=(U)height||mode!=s->mode){
            forget(s); r->reset=1;
        }else if(!forward(frame,s->frame)){ r->reason=REUSED_IMAGE; goto show; }
    }
    /* Publication IDs count results, not source images. A missed publication
     * could contain a competing candidate. No shortcut across that gap. */
    int skipped=s->gap==3 && seq-s->seq!=1u;
    s->seen=1; s->width=width; s->height=height; s->mode=mode;
    s->seq=seq; s->frame=frame; s->stamp=a->captured;
    if(a->now-a->captured>a->ttl_ms || a->now-a->captured>a->hold_ms){
        r->reason=LATE; if(!s->locked)forget(s); goto show;
    }
    r->fresh=1; r->scanned=n;
    if(!s->locked && s->hits && a->captured-s->last>gap_limit)forget(s);
    int dt=s->hits?(int)(a->captured-s->last):0;
    int span=min(dt,480);
    int px=(s->x+s->vx*span)/128,py=(s->y+s->vy*span)/128;
    int prior=!tap && s->hits;
    int sparse=(a->flags&(SPARSE|PREVIEW)) && a->confirm==3;
    for(int i=0;i<n;i++){
        const Byte *p=entry(b,i);
        int l=half(p+2),t=half(p+4),right=half(p+6),bottom=half(p+8);
        int w=right-l,h=bottom-t,score=p[10];
        if(!p[0]||p[0]>17||w<=0||h<=0||right>width||bottom>height||!score||score>100)continue;
        r->valid++;
        if((U)score<a->min_score){ r->weak++; continue; }
        if((U)min(w,h)<a->min_side){ r->tiny++; continue; }
        int x=l+right,y=t+bottom,cost=100-score;
        if(tap){
            int mx=(int)a->tap_x2,my=(int)a->tap_y2;
            if(mx<2*l||mx>2*right||my<2*t||my>2*bottom){r->far++; continue;}
            cost=abs_i(x-mx)+abs_i(y-my);
        }else if(prior){
            if(s->cls!=p[0]){ r->other++; continue; }
            if(w>2*s->w || h>2*s->h || w*2<s->w || h*2<s->h){r->far++; continue;}
            cost=(64*abs_i(x-px)+40*abs_i(w-s->w))/s->w
                +(64*abs_i(y-py)+40*abs_i(h-s->h))/s->h+(100-score)/5;
            if(cost>106+min(90,dt/2)){ r->far++; continue; }
        }
        r->eligible++; insert(r,b,i,cost);
    }
    if(!r->eligible){
        r->reason=tap?TAP_MISS:!n?EMPTY:r->far||r->other?OUTSIDE:FILTERED;
        s->reliable=0;
        if((a->flags&BRIDGE) && !tap && !n && !s->locked && s->hits>=2 && !s->gap && dt<220){
            s->gap=1; r->reason=GAP; goto show;
        }
        if(!s->locked)forget(s);
        goto show;
    }
    Rank best=r->top[0]; const Byte *p=entry(b,best.index);
    if(tap)forget(s);
    if(!s->locked && s->gap==1){
        if(r->eligible!=1 || best.cost>72)forget(s);
        else s->gap=2;
    }
    if(!tap && s->locked && (a->flags&PROTECT)){
        if(r->eligible>1){
            Rank second=r->top[1]; const Byte *q=entry(b,second.index);
            int close=second.cost-best.cost<30 && abs_i(x2(p)-x2(q))*3<s->w && abs_i(y2(p)-y2(q))*3<s->h;
            if(close || (U)(second.cost-best.cost)<a->margin){
                s->uncertain=1; s->reliable=0;
                r->reason=AMBIGUOUS; goto show;
            }
        }
    }
    /* Allow a brief gap after an isolated jump on a mature, slow track.
     * dt counts time since the last acceptance, so rejection cannot renew it. */
    if(!tap && (a->flags&SHOCK) && s->locked && s->reliable>=3 && s->hits>=6 && dt<160 &&
       r->eligible==1 && best.cost>=32 && min(s->w,s->h)>=16 &&
       abs_i(s->vx)*2<s->w && abs_i(s->vy)*2<s->h){s->uncertain=1;r->reason=JUMP;goto show;}
    /* Gap=3 marks a previously confirmed trajectory. It is set only after the
     * first new, valid observation and cannot smooth, refresh or emit a point
     * on its own. The second measurement still has to pass every normal gate. */
    int single=sparse && !tap && n==1 && s->hits && !s->uncertain &&
        min(s->w,s->h)>=8 && 4*abs_i(half(p+6)-half(p+2)-s->w)<=s->w &&
        4*abs_i(half(p+8)-half(p+4)-s->h)<=s->h;
    int resume=0,cancel=0,preview=0;
    if(s->locked && a->now-s->last>a->hold_ms){
        int keep=single && s->hits>=3 && (U)dt<=450 && best.cost<=72 &&
                 a->now-s->last<=a->hold_ms+180;
        forget(s);
        if(keep)s->gap=3;
    }else if(!s->locked && s->gap==3){
        int matched=!skipped && single && s->hits==1 && best.cost<=60 && dt<=120;
        resume=matched && (a->flags&SPARSE);
        preview=matched && !resume;
        cancel=!matched;
        s->gap=0;
    }
    s->reliable=(s->hits && best.cost<=23 && p[10]>=65)?(U)min(255,(int)s->reliable+1):0;
    update(s,a,p,dt);
    if(!s->locked && !tap && !resume && s->hits<a->confirm){
        r->reason=s->gap==3?RETURN_PENDING:preview?RETURN_PREVIEW:
                  cancel?(skipped?RETURN_SKIP:RETURN_CANCELLED):PENDING; goto show;
    }
    r->reason=tap?MANUAL:s->locked?MATCH:resume?RETURN_CONFIRMED:ACQUIRED;
    if(!s->locked){++s->session; s->locked=1;}
    r->chosen=best.index;
show:
    r->hits=s->hits;
    r->reliable=s->reliable; r->uncertain=s->uncertain;
    if(!s->locked || a->now-s->last>a->hold_ms || s->width!=(U)width ||
       s->height!=(U)height || s->mode!=mode)return;
    r->state=r->chosen>=0?TRACK:COAST;
    r->age=a->now-s->last; r->session=s->session; r->cls=s->cls;
    int lag=min((int)r->age,240);
    r->x_q8=bound(s->x+lag*s->vx,0,(int)s->width*256);
    r->y_q8=bound(s->y+lag*s->vy,0,(int)s->height*256);
    r->w=s->w; r->h=s->h;
}

#ifdef __wasm__
U state_bytes(void){return sizeof(State);}
U out_bytes(void){return sizeof(Result);}
#endif
