// Batched FP64 updates in every eigen-coordinate of each six-dimensional Gram.
#include <algorithm>
#include <vector>

extern "C" void finite_steps(int method, int n, const double *lambda,
                            const double *force, double h, int steps,
                            double damping, double *position) {
    std::fill(position, position+n, 0.);
    std::vector<double> velocity(n, 0.);
    for (int k=0; k<steps; ++k) {
        if (method == 0) {
            #pragma omp simd
            for (int i=0; i<n; ++i)
                position[i] += h*(force[i]-lambda[i]*position[i]);
        } else if (method == 1) {
            #pragma omp simd
            for (int i=0; i<n; ++i) {
                double x=position[i], f=force[i], l=lambda[i];
                double a=f-l*x;
                double b=f-l*(x+h*a/2);
                double c=f-l*(x+h*b/2);
                double d=f-l*(x+h*c);
                position[i] = x+h*(a+2*b+2*c+d)/6;
            }
        } else {
            #pragma omp simd
            for (int i=0; i<n; ++i) {
                double x=position[i], v=velocity[i], f=force[i], l=lambda[i];
                double a=v, av=f-l*x-damping*v;
                double b=v+h*av/2, bv=f-l*(x+h*a/2)-damping*b;
                double c=v+h*bv/2, cv=f-l*(x+h*b/2)-damping*c;
                double d=v+h*cv, dv=f-l*(x+h*c)-damping*d;
                position[i] = x+h*(a+2*b+2*c+d)/6;
                velocity[i] = v+h*(av+2*bv+2*cv+dv)/6;
            }
        }
    }
}
