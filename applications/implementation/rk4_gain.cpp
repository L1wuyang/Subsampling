#include <complex>

// Advance the scalar s=1 fit and its complex-step derivative together.
// Only the small projected score system uses this function.
extern "C" void lucas_gain(int n, const double* z, double h, int steps,
                           double* gain, double* slope) {
    using value = std::complex<double>;
    const double eps = 1e-20;
    for (int i = 0; i < n; ++i) {
        value u(0), v(0);
        const double f = h*h;
        const value g = f*value(z[i], eps);
        for (int j=0; j<steps; ++j) {
            const value a = j==0 ? value(f/4) : f-g*u-(3./j)*v;
            const value vb = v+0.5*a;
            const value b = f-g*(u+0.5*v)-(3./(j+0.5))*vb;
            const value vc = v+0.5*b;
            const value c = f-g*(u+0.5*vb)-(3./(j+0.5))*vc;
            const value vd = v+c;
            const value d = f-g*(u+vc)-(3./(j+1.))*vd;
            u += (v+2.*(vb+vc)+vd)/6.;
            v += (a+2.*(b+c)+d)/6.;
        }
        gain[i]=u.real();
        slope[i]=u.imag()/eps;
    }
}
