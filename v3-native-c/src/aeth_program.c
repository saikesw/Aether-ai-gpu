#define _CRT_SECURE_NO_WARNINGS
#include <windows.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <math.h>
#include <string.h>
#include "aeth_program.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

typedef struct { double m[4][4]; } Mat4;
static Mat4 identity(void) { Mat4 m; memset(&m, 0, sizeof m); m.m[0][0]=m.m[1][1]=m.m[2][2]=m.m[3][3]=1.0; return m; }
static Mat4 mul(Mat4 a, Mat4 b) { Mat4 r; memset(&r,0,sizeof r); for(int i=0;i<4;++i)for(int j=0;j<4;++j)for(int k=0;k<4;++k)r.m[i][j]+=a.m[i][k]*b.m[k][j]; return r; }
static void store_col(Mat4 a, float out[16]) { for(int c=0;c<4;++c)for(int r=0;r<4;++r)out[c*4+r]=(float)a.m[r][c]; }
static Mat4 rot_y(double a) { Mat4 m=identity(); double c=cos(a),s=sin(a); m.m[0][0]=c;m.m[0][2]=s;m.m[2][0]=-s;m.m[2][2]=c;return m; }
static Mat4 rot_x(double a) { Mat4 m=identity(); double c=cos(a),s=sin(a); m.m[1][1]=c;m.m[1][2]=-s;m.m[2][1]=s;m.m[2][2]=c;return m; }
static Mat4 perspective(double fov,double aspect,double nearz,double farz) {
    Mat4 m; memset(&m,0,sizeof m); double f=1.0/tan(fov*M_PI/360.0);
    m.m[0][0]=f/aspect;m.m[1][1]=f;m.m[2][2]=(farz+nearz)/(nearz-farz);m.m[2][3]=2*farz*nearz/(nearz-farz);m.m[3][2]=-1;return m;
}
static Mat4 look_at(double ex,double ey,double ez) {
    Mat4 m=identity(); double fx=-ex,fy=-ey,fz=-ez; double l=sqrt(fx*fx+fy*fy+fz*fz); fx/=l;fy/=l;fz/=l;
    /* s = f x up(0,1,0) = (-fz,0,fx), normalized */
    double sx=-fz,sy=0,sz=fx; l=sqrt(sx*sx+sz*sz); sx/=l;sz/=l;
    double ux=0.0,uy=1.0,uz=0.0;
    /* u = s x f */
    double uux=sy*fz-sz*fy, uuy=sz*fx-sx*fz, uuz=sx*fy-sy*fx;
    (void)ux;(void)uy;(void)uz;(void)uux;(void)uuy;(void)uuz;
    double ux2= -sz*fy, uy2= sz*fx - sx*fz, uz2= sx*fy; /* sy=0 */
    m.m[0][0]=sx;m.m[0][1]=0;m.m[0][2]=sz;m.m[0][3]=-(sx*ex+sz*ez);
    m.m[1][0]=ux2;m.m[1][1]=uy2;m.m[1][2]=uz2;m.m[1][3]=-(ux2*ex+uy2*ey+uz2*ez);
    m.m[2][0]=-fx;m.m[2][1]=-fy;m.m[2][2]=-fz;m.m[2][3]=fx*ex+fy*ey+fz*ez;
    return m;
}

typedef struct { float p[24][3], n[24][3]; uint32_t idx[36]; } CubeMesh;
static void cube_mesh(CubeMesh *m) {
    static const float normals[6][3]={{0,0,1},{0,0,-1},{1,0,0},{-1,0,0},{0,1,0},{0,-1,0}};
    static const int corners[6][4][3]={
        {{-1,-1,1},{1,-1,1},{1,1,1},{-1,1,1}}, {{1,-1,-1},{-1,-1,-1},{-1,1,-1},{1,1,-1}},
        {{1,-1,1},{1,-1,-1},{1,1,-1},{1,1,1}}, {{-1,-1,-1},{-1,-1,1},{-1,1,1},{-1,1,-1}},
        {{-1,1,1},{1,1,1},{1,1,-1},{-1,1,-1}}, {{-1,-1,-1},{1,-1,-1},{1,-1,1},{-1,-1,1}}};
    for(int f=0;f<6;++f){
        for(int v=0;v<4;++v){int i=f*4+v;for(int k=0;k<3;++k){m->p[i][k]=(float)corners[f][v][k];m->n[i][k]=normals[f][k];}}
        int b=f*4; int ix[6]={b,b+1,b+2,b,b+2,b+3}; for(int j=0;j<6;++j)m->idx[f*6+j]=(uint32_t)ix[j];
    }
}

static int append_command(AethBytes *b, uint32_t type, const void *payload, uint32_t bytes) {
    return aeth_packet_put(b, type, payload, bytes);
}
static int append_upload(AethBytes *b, const CubeMesh *m) {
    uint32_t vc=24, tc=12, bytes=(uint32_t)(sizeof(AethCmdMesh)+vc*12u+vc*12u+tc*12u);
    if (aeth_bytes_reserve(b,sizeof(AethPacketHeader)+bytes)) return -1;
    AethPacketHeader h={CMD_UPLOAD_VERTICES,bytes}; AethCmdMesh mh={vc,tc};
    memcpy(b->data+b->size,&h,sizeof h); b->size+=sizeof h;
    memcpy(b->data+b->size,&mh,sizeof mh); b->size+=sizeof mh;
    memcpy(b->data+b->size,m->p,vc*12u); b->size+=vc*12u;
    memcpy(b->data+b->size,m->n,vc*12u); b->size+=vc*12u;
    memcpy(b->data+b->size,m->idx,tc*12u); b->size+=tc*12u;
    return 0;
}

int aeth_program_build_cube(AethBytes *out, int width, int height, int frames) {
    if(width<=0||height<=0||width>1920||height>1080||frames<=0||frames>120) return -1;
    CubeMesh mesh; cube_mesh(&mesh);
    AethCmdMaterial mat; memset(&mat,0,sizeof mat);
    mat.base_color[0]=0.86f;mat.base_color[1]=0.31f;mat.base_color[2]=0.16f;mat.ambient=0.14f;mat.diffuse=0.82f;mat.specular=0.48f;mat.shininess=36.0f;
    AethCmdLight lights[3]; memset(lights,0,sizeof lights);
    double l1=sqrt(0.45*0.45+0.75*0.75+0.48*0.48), l2=sqrt(0.65*0.65+0.10*0.10+0.75*0.75), l3=sqrt(0.15*0.15+0.42*0.42+0.90*0.90);
    float lv[3][8]={{-0.45f/(float)l1,-0.75f/(float)l1,-0.48f/(float)l1,1.0f,0.94f,0.86f,0.92f,0},
                    {0.65f/(float)l2,0.10f/(float)l2,-0.75f/(float)l2,0.62f,0.78f,1.0f,0.42f,0},
                    {0.15f/(float)l3,-0.42f/(float)l3,0.90f/(float)l3,0.95f,0.58f,0.38f,0.22f,0}};
    for(int i=0;i<3;++i)memcpy(&lights[i],lv[i],sizeof(AethCmdLight));
    for(int i=0;i<frames;++i){
        double angle=(frames==1)?0.32:0.32+(double)i*(2.0*M_PI/(double)frames);
        Mat4 model=mul(rot_y(angle),rot_x(-0.46)); Mat4 view=look_at(0.0,1.15,5.6);
        Mat4 proj=perspective(43.0,(double)width/(double)height,0.1,80.0); Mat4 mvp=mul(mul(proj,view),model);
        AethCmdTransform t; store_col(mvp,t.mvp); store_col(model,t.model); t.view_pos[0]=0.0f;t.view_pos[1]=1.15f;t.view_pos[2]=5.6f;
        AethCmdClear c; c.width=width;c.height=height;c.gamma_mode=1;c.cull_mode=0;c.clear_color[0]=0.012f;c.clear_color[1]=0.020f;c.clear_color[2]=0.036f;
        uint32_t lc=3; AethBytes lb={0}; aeth_bytes_reserve(&lb,4+3*sizeof(AethCmdLight)); uint8_t* p=lb.data; memcpy(p,&lc,4);memcpy(p+4,lights,3*sizeof(AethCmdLight));
        int rc=0;
        rc|=append_command(out,CMD_CLEAR,&c,sizeof c); rc|=append_command(out,CMD_SET_MVP,&t,sizeof t);
        rc|=append_command(out,CMD_SET_MATERIAL,&mat,sizeof mat); rc|=append_command(out,CMD_SET_LIGHTS,p,4+(uint32_t)(3*sizeof(AethCmdLight)));
        rc|=append_upload(out,&mesh);
        AethCmdDraw draw; memset(&draw,0,sizeof draw);
        rc|=append_command(out,CMD_DRAW_INDEXED,&draw,sizeof draw);
        AethCmdPresent present; present.flags=0;present.reserved=0; rc|=append_command(out,CMD_PRESENT,&present,sizeof present);
        aeth_bytes_free(&lb); if(rc)return -1;
    }
    return 0;
}

int aeth_program_build_yuv_probe(AethBytes *out, int width, int height) {
    if(width<=0||height<=0||width>1920||height>1080) return -1;
    size_t plane=(size_t)width*(size_t)height; size_t bytes=sizeof(AethCmdYuv)+plane*3u;
    AethBytes pl={0}; if(aeth_bytes_reserve(&pl,bytes))return -1; memset(pl.data,0,bytes);
    AethCmdYuv y; memset(&y,0,sizeof y); y.src_w=(uint32_t)width;y.src_h=(uint32_t)height;y.dst_w=(uint32_t)width;y.dst_h=(uint32_t)height;y.gamma=1.0;
    memcpy(pl.data,&y,sizeof y);
    uint8_t *yy=pl.data+sizeof y,*uu=yy+plane,*vv=uu+plane;
    for(int r=0;r<height;++r)for(int c=0;c<width;++c){
        yy[r*width+c]=(uint8_t)(16+((c*2+r*3)%220));
        uu[r*width+c]=(uint8_t)(64+((c*3+r)%128));
        vv[r*width+c]=(uint8_t)(64+((c+r*2)%128));
    }
    int rc=aeth_packet_put(out,CMD_YUV_TO_RGB,pl.data,(uint32_t)bytes);
    aeth_bytes_free(&pl); if(rc)return -1;
    AethCmdPresent present;present.flags=0;present.reserved=0;return aeth_packet_put(out,CMD_PRESENT,&present,sizeof present);
}

int aeth_write_ppm(const wchar_t *path, const uint8_t *rgb, int width, int height) {
    FILE *f=NULL; if(_wfopen_s(&f,path,L"wb")) return -1; if(!f)return -1;
    fprintf(f,"P6\n%d %d\n255\n",width,height); size_t n=(size_t)width*height*3; size_t wrote=fwrite(rgb,1,n,f); fclose(f); return wrote==n?0:-1;
}

static int ppm_token(FILE *f,char *buf,int cap) { int c,n=0; do{c=fgetc(f);}while(c==' '||c=='\n'||c=='\r'||c=='\t'); if(c=='#'){while(c!='\n'&&c!=EOF)c=fgetc(f);return ppm_token(f,buf,cap);} while(c!=EOF&&c!=' '&&c!='\n'&&c!='\r'&&c!='\t'&&n<cap-1){buf[n++]=(char)c;c=fgetc(f);}buf[n]=0;return n?0:-1; }
int aeth_read_ppm(const wchar_t *path, uint8_t **rgb, int *width, int *height) {
    FILE *f=NULL; if(_wfopen_s(&f,path,L"rb")||!f)return -1; char a[32],b[32],c[32];
    if(ppm_token(f,a,sizeof a)||strcmp(a,"P6")||ppm_token(f,b,sizeof b)||ppm_token(f,c,sizeof c)){fclose(f);return -2;}
    int w=atoi(b),h=atoi(c); if(w<=0||h<=0||w>4096||h>4096){fclose(f);return -3;}
    char maxs[32]; if(ppm_token(f,maxs,sizeof maxs)||atoi(maxs)!=255){fclose(f);return -4;}
    size_t n=(size_t)w*h*3u; uint8_t *p=(uint8_t*)malloc(n); if(!p){fclose(f);return -5;}
    if(fread(p,1,n,f)!=n){free(p);fclose(f);return -6;} fclose(f); *rgb=p;*width=w;*height=h;return 0;
}
