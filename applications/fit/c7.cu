#include <cuda_runtime.h>
#include <cooperative_groups.h>

// C.7 with the previous velocity eliminated algebraically for affine F.
// beta, displacement and both alternating look-ahead vectors start at zero.
// One warp owns a row. Each grid-wide barrier completes one original update.
__global__ void advance(const double* gram, const double* rhs, const double* coeff,
                        double* beta, double* displacement, double* look0, double* look1,
                        int n, int steps) {
    auto grid = cooperative_groups::this_grid();
    const int lane = threadIdx.x % 32;
    const int warp = (blockIdx.x * blockDim.x + threadIdx.x) / 32;
    const int stride = (gridDim.x * blockDim.x) / 32;
    for (int k=0; k<steps; ++k) {
        const double* current = k % 2 ? look1 : look0;
        double* next = k % 2 ? look0 : look1;
        for (int row=warp; row<n; row+=stride) {
            double sum=0.;
            for (int i=lane; i<n; i+=32)
                sum=fma(gram[row*n+i], current[i], sum);
            for (int offset=16; offset>0; offset/=2)
                sum += __shfl_down_sync(0xffffffff, sum, offset);
            if (!lane) {
                double delta=fma(coeff[4*k],displacement[row],coeff[4*k+1]*(coeff[4*k+3]*rhs[row]-sum));
                displacement[row]=delta;
                beta[row]+=delta;
                next[row]=fma(coeff[4*k+2],delta,beta[row]);
            }
        }
        grid.sync();
    }
}

extern "C" int c7_run(const double* gram,const double* rhs,const double* coeff,double* work,
                      int n,int steps,cudaStream_t stream) {
    int dev=0,sm=0,limit=0;
    cudaError_t e=cudaGetDevice(&dev);
    if(e!=cudaSuccess)return (int)e;
    e=cudaDeviceGetAttribute(&sm,cudaDevAttrMultiProcessorCount,dev);
    if(e!=cudaSuccess)return (int)e;
    const int threads=128;
    e=cudaOccupancyMaxActiveBlocksPerMultiprocessor(&limit,advance,threads,0);
    if(e!=cudaSuccess)return (int)e;
    const int blocks=min((n+3)/4,sm*limit);
    double *delta=work+n,*a=work+2*n,*b=work+3*n;
    e=cudaMemsetAsync(work,0,4*n*sizeof(double),stream);
    if(e!=cudaSuccess)return (int)e;
    void* args[]={&gram,&rhs,&coeff,&work,&delta,&a,&b,&n,&steps};
    return (int)cudaLaunchCooperativeKernel((void*)advance,blocks,threads,args,0,stream);
}
