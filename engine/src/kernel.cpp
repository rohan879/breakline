#include <cstdint>

extern "C" {
#include "breakline_engine.h"
}

extern "C" const char *bl_version(void) {
  return "breakline-engine 0.0.1";
}

extern "C" int32_t bl_run(const bl_params *p, const bl_edge *edges,
                          const float *dem, const float *h0,
                          const float *inflow_q, const float *stage,
                          float *out_max_h, float *out_frames,
                          float *out_outflow, double *out_stats) {
  (void)p;
  (void)edges;
  (void)dem;
  (void)h0;
  (void)inflow_q;
  (void)stage;
  (void)out_max_h;
  (void)out_frames;
  (void)out_outflow;
  (void)out_stats;
  return 2;
}
