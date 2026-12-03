"""Fixed-step FP64 fitting on GPU. A captured block executes every GEMV and RK stage."""

import torch


_BLOCK = 32
_plans = {}


class _Workspace:
    def __init__(self, gram, rhs, p):
        self.g = gram.contiguous().clone()
        self.rhs = rhs.contiguous().clone()
        self.method, self.h, self.eta = p["method"], p["dt"], p["eta"]
        self.u, self.vel = torch.zeros_like(rhs), torch.zeros_like(rhs)
        self.x, self.forcing, self.inc = (torch.empty_like(rhs) for _ in range(3))
        self.a, self.b, self.c, self.d = (torch.empty_like(rhs) for _ in range(4))
        self.av, self.bv, self.cv, self.dv = (torch.empty_like(rhs) for _ in range(4))

    def force(self, at, out, time=None, velocity=None):
        source = self.rhs if time is None else torch.mul(self.rhs, time, out=self.forcing)
        torch.addmv(source, self.g, at, alpha=-1., out=out)
        if velocity is not None:
            out.add_(velocity, alpha=-self.eta)

    def combine(self, state, a, b, c, d):
        torch.add(a, b, alpha=2., out=self.inc)
        self.inc.add_(c, alpha=2.).add_(d)
        state.add_(self.inc, alpha=self.h / 6.)

    def step(self, coeff):
        h = self.h
        u, vel, x = self.u, self.vel, self.x
        a, b, c, d = self.a, self.b, self.c, self.d
        if self.method == "Landweber":
            self.force(u, a)
            u.add_(a, alpha=h)
        elif self.method == "Nesterov":
            torch.sub(u, vel, out=b)
            torch.addcmul(u, b, coeff[0], out=x)
            self.force(x, a)
            vel.copy_(u)
            torch.add(x, a, alpha=h, out=u)
        elif self.method == "Showalter":
            self.force(u, a)
            self.force(torch.add(u, a, alpha=h/2, out=x), b)
            self.force(torch.add(u, b, alpha=h/2, out=x), c)
            self.force(torch.add(u, c, alpha=h, out=x), d)
            self.combine(u, a, b, c, d)
        else:
            damped = self.method == "HBF"
            t, mid, end = (None, None, None) if damped else coeff.unbind()
            av, bv, cv, dv = self.av, self.bv, self.cv, self.dv
            self.force(u, av, t, vel if damped else None)
            torch.add(vel, av, alpha=h/2, out=b)
            self.force(torch.add(u, vel, alpha=h/2, out=x), bv, mid, b if damped else None)
            torch.add(vel, bv, alpha=h/2, out=c)
            self.force(torch.add(u, b, alpha=h/2, out=x), cv, mid, c if damped else None)
            torch.add(vel, cv, alpha=h, out=d)
            self.force(torch.add(u, c, alpha=h, out=x), dv, end, d if damped else None)
            self.combine(u, vel, b, c, d)
            self.combine(vel, av, bv, cv, dv)


def _schedule(p, rhs):
    h, steps = p["dt"], p["steps"]
    if p["method"] == "Nesterov":
        entries = [[max(j-2, 0)/j] for j in range(1, steps+1)]
    elif p["method"] == "SOAR":
        entries = [[j*h, j*h + h/2, j*h + h] for j in range(steps)]
    else:
        return None
    return rhs.new_tensor(entries)


class _GraphPlan:
    def __init__(self, gram, rhs, p):
        self.steps, self.T = p["steps"], p["T"]
        self.work = _Workspace(gram, rhs, p)
        self.schedule = _schedule(p, rhs)
        self.coeffs = None
        if self.schedule is not None:
            self.coeffs = self.schedule[:_BLOCK].clone()
        self.graphs = {}
        # Instantiate cuBLAS on the same stream used for capture.
        stream = torch.cuda.Stream(device=rhs.device)
        stream.wait_stream(torch.cuda.current_stream(rhs.device))
        with torch.cuda.stream(stream):
            self.work.step(None if self.coeffs is None else self.coeffs[0])
        stream.synchronize()
        lengths = {min(_BLOCK, self.steps), self.steps % _BLOCK} - {0}
        for count in sorted(lengths):
            graph = torch.cuda.CUDAGraph()
            with torch.cuda.graph(graph, stream=stream):
                for i in range(count):
                    self.work.step(None if self.coeffs is None else self.coeffs[i])
            self.graphs[count] = graph

    def run(self, gram, rhs):
        w = self.work
        w.g.copy_(gram)
        w.rhs.copy_(rhs)
        w.u.zero_()
        w.vel.zero_()
        for start in range(0, self.steps, _BLOCK):
            count = min(_BLOCK, self.steps-start)
            if self.coeffs is not None:
                self.coeffs[:count].copy_(self.schedule[start:start+count])
            self.graphs[count].replay()
        return w.u / self.T if w.method == "SOAR" else w.u.clone()


def _ridge(gram, rhs, p):
    lhs = gram.clone()
    lhs.diagonal().add_(p["alpha"])
    lower, _ = torch.linalg.cholesky_ex(lhs)
    z = torch.linalg.solve_triangular(lower, rhs[:, None], upper=False)
    return torch.linalg.solve_triangular(lower.T, z, upper=True).ravel()


@torch.no_grad()
def prepare(gram, rhs, p):
    """Call outside measurement with a finite Gram/RHS of the intended size."""
    if p["method"] == "Ridge":
        _ridge(gram, rhs, p)
        return
    if p["method"] not in ("Landweber", "Showalter", "HBF", "Nesterov", "SOAR"):
        raise ValueError(p["method"])
    key = (rhs.device, rhs.numel(), p["method"], p["steps"], p["dt"], p["T"], p["eta"])
    if key not in _plans:
        with torch.cuda.device(rhs.device):
            _plans[key] = _GraphPlan(gram, rhs, p)
    return _plans[key]


@torch.no_grad()
def solve(gram, rhs, p):
    """Return full-length GPU coefficients in the primal or dual Gram coordinates."""
    if not rhs.is_cuda or rhs.dtype != torch.float64 or gram.dtype != torch.float64:
        raise ValueError("The benchmark expects float64 CUDA Gram and RHS")
    if p["method"] == "Ridge":
        return _ridge(gram, rhs, p)
    return prepare(gram, rhs, p).run(gram, rhs)
