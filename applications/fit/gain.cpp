// SOAR equation (C.7), general damping. The tangent is with respect to the Gram eigenvalue.
#include <cmath>
extern "C" void lucas_gain(int n,const double* x,double s,double h,int steps,double* g,double* dg) {
    for (int i=0;i<n;++i) {
        double b=0.,z=0.,bp=0.,zp=0.;
        for(int k=1;k<=steps;++k) {
            const double A=2.*k/(2.*k+2.*s+1.), B=(2.*k-2.*s+1.)/(2.*k+2.);
            const double a=(2.*k-2.*s+1.)*(k+1.)/(k*(2.*k+2.*s+3.));
            double w=A*(z+h/2*(1.-x[i]*b)), wp=A*(zp-h/2*(b+x[i]*bp));
            b+=h*w; bp+=h*wp;
            double q=b+2*h*a*w, qp=bp+2*h*a*wp;
            z=B*w+h/2*(1.-x[i]*q); zp=B*wp-h/2*(q+x[i]*qp);
        }
        g[i]=b; dg[i]=bp;
    }
}
