// Static evidence-page text fixed by EVALUATION §2.1–2.2 (no summary field).

export const HONEST_FRAMING =
  "a plane fitted to the gauge level scores a similar CSI, so the outline match shows that the terrain and levels are right, not that the hydraulics are skilful. The hydraulic evidence is §2.2.";

export interface PhysicsTest {
  name: string;
  file: string;
  line: number;
}

// EVALUATION §2.2 item 3; test names in tests/engine/test_physics.py.
export const PHYSICS_TESTS: PhysicsTest[] = [
  { name: "Lake at rest", file: "tests/engine/test_physics.py", line: 126 },
  {
    name: "Mass conservation",
    file: "tests/engine/test_physics.py",
    line: 255,
  },
  {
    name: "Rotation symmetry",
    file: "tests/engine/test_physics.py",
    line: 282,
  },
  {
    name: "Wall blocking",
    file: "tests/engine/test_physics.py",
    line: 318,
  },
];
