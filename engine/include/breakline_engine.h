#include <stdint.h>
typedef struct {
  int32_t rows, cols;      /* grid */
  float   dx, dt;          /* m, s (fixed step) */
  int32_t steps;           /* number of time steps */
  float   manning_n;       /* uniform roughness */
  float   active_max_z;    /* cells with dem > this are never wet (skipped) */
  float   max_depth;       /* stability guard: any h > max_depth or NaN -> return 1 */
  int32_t n_frames;        /* snapshots written to out_frames */
  int32_t frame_every;     /* steps between snapshots; snapshot i taken after step (i+1)*frame_every */
  int32_t n_edges;
} bl_params;

typedef struct {
  int32_t edge;   /* 0=N, 1=S, 2=E, 3=W */
  int32_t start;  /* first cell along the edge (col for N/S, row for E/W), inclusive */
  int32_t end;    /* exclusive */
  int32_t kind;   /* 0=inflow (uses inflow_q), 1=stage (uses stage), 2=free (uses free_slope) */
  float   free_slope; /* m/m, kind=2 only */
} bl_edge;

/* Returns 0 ok, 1 unstable, 2 invalid arguments. Thread-safe (no globals). */
int32_t bl_run(const bl_params *p, const bl_edge *edges,
               const float *dem,       /* rows*cols */
               const float *h0,        /* rows*cols initial depth */
               const float *inflow_q,  /* steps: unit discharge m2/s for inflow edges */
               const float *stage,     /* steps: water level m AOD for stage edges (may be NULL if none) */
               float *out_max_h,       /* rows*cols: max depth m over steps after the 1 h warm-up, not seeded with h0 */
               float *out_frames,      /* n_frames*rows*cols */
               float *out_outflow,     /* n_frames: mean outflow m3/s over each frame interval */
               double *out_stats);     /* [0] mass error m3, [1] inflow volume m3, [2] max depth m (as out_max_h), [3] max mean stage on downstream edges m AOD over steps after the 1 h warm-up */

/* Running maxima start after a 1 h (3600 s) warm-up from window start: with
   warm_steps = round(3600 / dt), step it counts when it >= warm_steps. */

const char *bl_version(void);   /* e.g. "breakline-engine 1.0.0" */
