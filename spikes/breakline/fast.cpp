#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <omp.h>
#include <vector>
using namespace std;
// Local-inertia finite volumes, unit-width discharges. Two Newton iterations
// for cbrt.
static inline float flux(float z1, float z2, float a, float b, float q,
                         float prev, float next, float transverse, float dt,
                         float dx, float rough) {
  float depth = max(a, b) - max(z1, z2), h = max(0.001f, depth);
  float force = (9.81f * dt / dx) * h * (a - b);
  float num = .9f * q + .05f * (prev + next) + force;
  num = num * (a - b) < 0 ? q + force : num;
  uint32_t u;
  memcpy(&u, &h, 4);
  u = u / 3 + 709921077;
  float c;
  memcpy(&c, &u, 4);
  c = (2 * c + h / (c * c)) * (1.f / 3);
  c = (2 * c + h / (c * c)) * (1.f / 3);
  float k = h * h * c;
  float drag =
      9.81f * dt * rough * rough * sqrtf(q * q + transverse * transverse);
  return depth > .001f ? num * k / (k + drag) : 0;
}
extern "C" void solve(int N, int n, int m, float dx, float dt, int steps,
                      float rough, int in0, int in1, int out0, int out1,
                      const float *dem, const float *initial, const float *flow,
                      const float *head, float *output, double *stat) {
  // Running max starts after a 1 h (3600 s) warm-up (ENGINE §2.5), as in the engine.
  // Clamp before rounding: 3600/dt can exceed LLONG_MAX for tiny dt.
  const double warm_dbl = 3600.0 / (double)dt;
  const long long warm_ll = warm_dbl > steps ? steps : llround(warm_dbl);
  const int warm_steps = (int)warm_ll;
#pragma omp parallel for schedule(static, 1) num_threads(N)
  for (int s = 0; s < N; s++) {
    int M = m + 32, len = M * (n + 2);
    vector<float> Z(len, 1000), H(len), X(len), Y(len), U(len), V(len), A(len),
        P(len);
    float *z = Z.data() + M + 16, *h = H.data() + M + 16,
          *x = X.data() + M + 16, *y = Y.data() + M + 16,
          *u = U.data() + M + 16, *v = V.data() + M + 16,
          *a = A.data() + M + 16, *p = P.data() + M + 16;
    vector<int> lo(n), hi(n);
    double ini = 0, exitVol = 0, entrance = 0;
    for (int j = 0; j < n; j++) {
      int l = m - 1, r = 0;
      for (int i = 0; i < m; i++) {
        int k = j * M + i;
        z[k] = dem[(s * n + j) * m + i];
        h[k] = (z[k] >= 19.0f ? 0.0f : initial[j * m + i]);
        p[k] = 0.0f;
        ini += h[k];
        a[k] = h[k] + z[k];
        if (z[k] < 26.0f) {
          l = min(l, i);
          r = max(r, i);
        }
      }
      lo[j] = j * M + max(l - 1, 0);
      hi[j] = j * M + min(r + 2, m);
    }
    for (int i = 0; i < m; i++) {
      a[n * M + i] = 1000;
    }
    for (int j = 0; j < n; j++) {
      a[j * M + m] = 1000;
    }
    for (int it = 0; it < steps; it++) {
      for (int j = 0; j < n; j++) {
        int end = hi[j];
#pragma omp simd
        for (int k = lo[j]; k < end; k++) {
          u[k] = flux(z[k], z[k + 1], a[k], a[k + 1], x[k], x[k - 1], x[k + 1],
                      .25f * (y[k - M] + y[k + 1 - M] + y[k] + y[k + 1]), dt,
                      dx, rough);
          v[k] = flux(z[k], z[k + M], a[k], a[k + M], y[k], y[k - M], y[k + M],
                      .25f * (x[k - 1] + x[k] + x[k + M - 1] + x[k + M]), dt,
                      dx, rough);
        }
      }
      for (int i = in0; i < in1; i++)
        v[i - M] = flow[it];
      entrance += flow[it] * (in1 - in0);
      for (int i = out0; i < out1; i++) {
        int k = (n - 1) * M + i;
        v[k] = flux(z[k], z[k], a[k], head[it], y[k], y[k], y[k], 0, dt, dx,
                    rough);
        exitVol += v[k];
      }
      for (int j = 0; j < n; j++) {
        int end = hi[j];
#pragma omp simd
        for (int k = lo[j]; k < end; k++) {
          float now =
              max(0.f, h[k] + (dt / dx) * (u[k - 1] - u[k] + v[k - M] - v[k]));
          h[k] = now;
          a[k] = z[k] + now;
          if (it >= warm_steps) p[k] = max(now, p[k]);
        }
      }
      swap(x, u);
      swap(y, v);
    }
    double vol = 0;
    for (int j = 0; j < n; j++)
      for (int i = 0; i < m; i++) {
        vol += h[j * M + i];
        output[(s * n + j) * m + i] = p[j * M + i];
      }
    stat[s * 2] = ((vol - ini) * dx * dx + (exitVol - entrance) * dt * dx);
    stat[s * 2 + 1] = entrance * dt * dx;
  }
}
