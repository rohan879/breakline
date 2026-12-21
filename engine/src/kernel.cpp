#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <limits>
#include <vector>

extern "C" {
#include "breakline_engine.h"
}

// Local-inertia finite volumes, unit-width discharges. Two Newton iterations
// for cbrt. Numerics are identical to the reference kernel in tests/reference/.
static inline float flux(float z1, float z2, float a, float b, float q,
                         float prev, float next, float transverse, float dt,
                         float dx, float rough) {
  float depth = std::max(a, b) - std::max(z1, z2), h = std::max(0.001f, depth);
  float force = (9.81f * dt / dx) * h * (a - b);
  float num = .9f * q + .05f * (prev + next) + force;
  num = num * (a - b) < 0 ? q + force : num;
  uint32_t u;
  std::memcpy(&u, &h, 4);
  u = u / 3 + 709921077;
  float c;
  std::memcpy(&c, &u, 4);
  c = (2 * c + h / (c * c)) * (1.f / 3);
  c = (2 * c + h / (c * c)) * (1.f / 3);
  float k = h * h * c;
  float drag =
      9.81f * dt * rough * rough * std::sqrt(q * q + transverse * transverse);
  return depth > .001f ? num * k / (k + drag) : 0;
}

extern "C" const char *bl_version(void) {
  return "breakline-engine 0.0.1";
}

extern "C" int32_t bl_run(const bl_params *p, const bl_edge *edges,
                          const float *dem, const float *h0,
                          const float *inflow_q, const float *stage,
                          float *out_max_h, float *out_frames,
                          float *out_outflow, double *out_stats) {
  if (!p) return 2;
  if (p->rows <= 0 || p->cols <= 0) return 2;
  if (p->steps < 0) return 2;
  if (!std::isfinite(p->dx) || !(p->dx > 0)) return 2;
  if (!std::isfinite(p->dt) || !(p->dt > 0)) return 2;
  if (!std::isfinite(p->manning_n) || p->manning_n < 0) return 2;
  if (!std::isfinite(p->active_max_z)) return 2;
  if (!std::isfinite(p->max_depth) || !(p->max_depth > 0)) return 2;
  if (p->n_frames < 0 || p->n_edges < 0) return 2;
  if (p->n_frames > 0) {
    if (p->frame_every <= 0) return 2;
    if (p->n_frames > p->steps / p->frame_every) return 2;
  }
  if (!dem || !h0 || !out_max_h || !out_stats) return 2;
  if (p->n_frames > 0 && (!out_frames || !out_outflow)) return 2;
  if (p->n_edges > 0 && !edges) return 2;

  bool has_inflow = false, has_stage = false;
  for (int32_t e = 0; e < p->n_edges; ++e) {
    const bl_edge &ed = edges[e];
    if (ed.edge < 0 || ed.edge > 3) return 2;
    if (ed.kind < 0 || ed.kind > 2) return 2;
    int32_t limit = (ed.edge == 0 || ed.edge == 1) ? p->cols : p->rows;
    if (ed.start < 0 || ed.end < ed.start || ed.end > limit) return 2;
    if (!std::isfinite(ed.free_slope)) return 2;
    // Two edges claiming the same boundary face are ambiguous.
    for (int32_t f = 0; f < e; ++f) {
      const bl_edge &prev = edges[f];
      if (prev.edge == ed.edge &&
          std::max(prev.start, ed.start) < std::min(prev.end, ed.end))
        return 2;
    }
    if (ed.kind == 0) has_inflow = true;
    if (ed.kind == 1) has_stage = true;
  }
  if (p->steps > 0 && has_inflow && !inflow_q) return 2;
  if (p->steps > 0 && has_stage && !stage) return 2;

  const int n = p->rows, m = p->cols;
  const int64_t M64 = (int64_t)m + 32;
  const int64_t len64 = M64 * ((int64_t)n + 2);
  if (len64 > std::numeric_limits<int32_t>::max()) return 2;
  const int M = (int)M64, len = (int)len64;

  // Padded arrays: 16 columns plus one row each side; padding z = 1000 acts as
  // a wall. Interior cell (j, i) sits at k = j*M + i from the offset pointer.
  std::vector<float> Z(len, 1000), H(len), X(len), Y(len), U(len), V(len),
      A(len), P(len);
  std::vector<uint8_t> live(len, 0);
  float *z = Z.data() + M + 16, *h = H.data() + M + 16,
        *x = X.data() + M + 16, *y = Y.data() + M + 16,
        *u = U.data() + M + 16, *v = V.data() + M + 16,
        *a = A.data() + M + 16, *p_max = P.data() + M + 16;
  std::vector<int> lo(n), hi(n);
  double ini = 0, exitVol = 0, entrance = 0;
  const float max_depth = p->max_depth;
  const float active_max_z = p->active_max_z;
  for (int j = 0; j < n; j++) {
    int l = m - 1, r = 0;
    for (int i = 0; i < m; i++) {
      float zv = dem[j * m + i];
      if (!std::isfinite(zv)) return 1;
      if (zv < active_max_z) {
        l = std::min(l, i);
        r = std::max(r, i);
      }
    }
    const int c0 = std::max(l - 1, 0), c1 = std::min(r + 2, m);
    lo[j] = j * M + c0;
    hi[j] = j * M + c1;
    for (int i = 0; i < m; i++) {
      int k = j * M + i;
      float zv = dem[j * m + i];
      float hh = h0[j * m + i];
      if (!std::isfinite(hh) || !(hh <= max_depth)) return 1;
      if (i < c0 || i >= c1 || zv > active_max_z) {
        // Cells above active_max_z, or outside the row band, are skipped:
        // they never wet and every face touching them is zeroed below.
        z[k] = zv;
        a[k] = zv;
        p_max[k] = h[k] = 0;
        continue;
      }
      live[k] = 1;
      z[k] = zv;
      h[k] = hh;
      p_max[k] = 0.f;
      ini += h[k];
      a[k] = h[k] + z[k];
    }
  }
  for (int i = 0; i < m; i++) a[n * M + i] = 1000;
  for (int j = 0; j < n; j++) a[j * M + m] = 1000;

  // Faces the flux loop writes that touch a skipped cell. They are zeroed
  // after each flux pass, so skipped cells never take water whatever the
  // surface elevation.
  std::vector<int> zero_u, zero_v;
  for (int j = 0; j < n; j++) {
    for (int k = lo[j]; k < hi[j]; k++) {
      if (!(live[k] && live[k + 1])) zero_u.push_back(k);
      if (!(live[k] && live[k + M])) zero_v.push_back(k);
    }
  }

  if (p->steps > 0) {
    if (has_inflow) {
      for (int it = 0; it < p->steps; ++it)
        if (!std::isfinite(inflow_q[it])) return 1;
    }
    if (has_stage) {
      for (int it = 0; it < p->steps; ++it)
        if (!std::isfinite(stage[it])) return 1;
    }
  }

  const float dt = p->dt, dx = p->dx, rough = p->manning_n;
  // Running maxima start after a 1 h (3600 s) warm-up (ENGINE §2.5): the cold
  // start (zero flux, zero drag on step 0, water surface above the dry
  // floodplain) emits a sloshing impulse that settles in about 20 min. Step
  // `it` ends at (it + 1) * dt, so steps from warm_steps on are past it.
  // dt is a float (0.2f is slightly above 0.2), so round to the nearest step
  // rather than truncating. Clamp 3600/dt to the window length before
  // rounding: for tiny dt it can exceed LLONG_MAX, and then no step is past
  // the warm-up.
  const double warm_dbl = 3600.0 / static_cast<double>(dt);
  const long long warm_ll =
      warm_dbl > p->steps ? p->steps : std::llround(warm_dbl);
  const int warm_steps = static_cast<int>(warm_ll);
  double outflow_interval = 0.0;
  double max_mean_stage = -std::numeric_limits<double>::infinity();
  bool have_downstream = false;
  for (int it = 0; it < p->steps; it++) {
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
    for (int idx : zero_u) u[idx] = 0.f;
    for (int idx : zero_v) v[idx] = 0.f;

    // Boundary edges. u[k] flows from k to k+1 (east), v[k] from k to k+M
    // (south). Outward flux is -q on N/W and +q on S/E.
    double step_outflow = 0.0;
    double stage_sum = 0.0;
    int stage_count = 0;
    for (int32_t e = 0; e < p->n_edges; ++e) {
      const bl_edge &ed = edges[e];
      const bool free_edge = ed.kind == 2;
      for (int c = ed.start; c < ed.end; ++c) {
        int k = ed.edge == 0   ? c
                : ed.edge == 1 ? (n - 1) * M + c
                : ed.edge == 2 ? c * M + (m - 1)
                               : c * M;
        if (!live[k]) continue;  // skipped cells never take boundary flux
        if (ed.kind == 0) {
          float q = inflow_q[it];
          if (ed.edge == 0)  // N: face v[k - M]
            v[k - M] = q;
          else if (ed.edge == 1)  // S: face v[k]
            v[k] = -q;
          else if (ed.edge == 2)  // E: face u[k]
            u[k] = -q;
          else  // W: face u[k - 1]
            u[k - 1] = q;
          entrance += q;
          continue;
        }
        float st = free_edge ? a[k] - ed.free_slope * dx : stage[it];
        float q;
        if (ed.edge == 0) {
          q = flux(z[k], z[k], st, a[k], y[k - M], y[k - M], y[k - M], 0, dt,
                   dx, rough);
          v[k - M] = q;
          q = -q;
        } else if (ed.edge == 1) {
          q = flux(z[k], z[k], a[k], st, y[k], y[k], y[k], 0, dt, dx, rough);
          v[k] = q;
        } else if (ed.edge == 2) {
          q = flux(z[k], z[k], a[k], st, x[k], x[k], x[k], 0, dt, dx, rough);
          u[k] = q;
        } else {
          q = flux(z[k], z[k], st, a[k], x[k - 1], x[k - 1], x[k - 1], 0, dt,
                   dx, rough);
          u[k - 1] = q;
          q = -q;
        }
        // q is now the outward (out-of-domain) flux at this boundary cell.
        exitVol += q;
        step_outflow += q;
        stage_sum += st;
        stage_count++;
      }
    }
    if (stage_count > 0) {
      double mean_stage = stage_sum / stage_count;
      if (!std::isfinite(mean_stage)) return 1;  // every step, warm-up or not
      if (it >= warm_steps) {
        if (!have_downstream || mean_stage > max_mean_stage)
          max_mean_stage = mean_stage;
        have_downstream = true;
      }
    }

    const bool record_max = it >= warm_steps;
    int bad = 0;
    for (int j = 0; j < n; j++) {
      int end = hi[j];
#pragma omp simd reduction(| : bad)
      for (int k = lo[j]; k < end; k++) {
        float raw =
            h[k] + (dt / dx) * (u[k - 1] - u[k] + v[k - M] - v[k]);
        float now = std::max(0.f, raw);
        bad |= !(raw <= max_depth) || !std::isfinite(raw);
        h[k] = now;
        a[k] = z[k] + now;
        p_max[k] = record_max ? std::max(now, p_max[k]) : p_max[k];
      }
    }
    if (bad) return 1;

    std::swap(x, u);
    std::swap(y, v);

    outflow_interval += step_outflow;
    if (p->n_frames > 0 && (it + 1) % p->frame_every == 0) {
      int fi = (it + 1) / p->frame_every - 1;
      if (fi < p->n_frames) {
        float *dst = out_frames + (int64_t)fi * n * m;
        for (int j = 0; j < n; j++)
          for (int i = 0; i < m; i++) dst[j * m + i] = h[j * M + i];
        double mean_outflow = outflow_interval * dx / p->frame_every;
        if (!(std::fabs(mean_outflow) <=
              (double)std::numeric_limits<float>::max()))
          return 1;
        out_outflow[fi] = (float)mean_outflow;
        outflow_interval = 0.0;
      }
    }
  }

  double vol = 0, max_h = 0;
  for (int j = 0; j < n; j++)
    for (int i = 0; i < m; i++) {
      vol += h[j * M + i];
      float mh = p_max[j * M + i];
      out_max_h[j * m + i] = mh;
      if (mh > max_h) max_h = mh;
    }
  double mass_error = (vol - ini) * dx * dx + (exitVol - entrance) * dt * dx;
  double inflow_volume = entrance * dt * dx;
  double downstream_stage = have_downstream ? max_mean_stage : 0.0;
  if (!std::isfinite(mass_error) || !std::isfinite(inflow_volume) ||
      !std::isfinite(max_h) || !std::isfinite(downstream_stage))
    return 1;
  out_stats[0] = mass_error;
  out_stats[1] = inflow_volume;
  out_stats[2] = max_h;
  out_stats[3] = downstream_stage;
  return 0;
}
