// All eigen-directions are retained. Advance every finite C.7 step in FP64.
#include <algorithm>
#include <vector>
extern "C" void c7(int n, const double *x, double h, int steps, double s,
                   double *u, double *der, int tangent) {
    std::fill(u, u+n, 0.);
    std::fill(der, der+n, 0.);
    std::vector<double> d(n), dp(n);
    for (int k=1; k<=steps; ++k) {
        double j=k-1., c=2.*k/(2.*k+2.*s+1.);
        double m=k==1 ? 0. : c*(2.*j+1.-2.*s)/(2.*j+2.);
        double a=k==1 ? 0. : (2.*j-2.*s+1.)*(j+1.)/(j*(2.*j+2.*s+3.));
        double scale=h*h*c*(k==1 ? .5 : 1.);
        if(tangent) {
            #pragma omp simd
            for(int i=0;i<n;++i) {
                double z=u[i]+a*d[i], zp=der[i]+a*dp[i];
                dp[i]=m*dp[i]-scale*(z+x[i]*zp);
                der[i]+=dp[i];
                d[i]=m*d[i]+scale*(1.-x[i]*z);
                u[i]+=d[i];
            }
        } else {
            #pragma omp simd
            for(int i=0;i<n;++i) {
                d[i]=m*d[i]+scale*(1.-x[i]*(u[i]+a*d[i]));
                u[i]+=d[i];
            }
        }
    }
}
