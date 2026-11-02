export const CAMERA_Z = 2.42;
export const FOCAL = 1.45;
export const CENTER = { x: 0, y: 0.06, z: 0 };
export const BODY_RADIUS = 0.46;

export const MOODS = {
  idle: { energy: 0.42, focus: 0.15, voice: 0, flow: 0.9 },
  listening: { energy: 0.72, focus: 1, voice: 0, flow: 1.05 },
  thinking: { energy: 0.8, focus: 0.45, voice: 0.05, flow: 1.48 },
  speaking: { energy: 0.76, focus: 0.35, voice: 1, flow: 1.12 },
  cancelling: { energy: 0.36, focus: 0.05, voice: 0, flow: 0.7 },
};

export function moodFor(state) {
  return MOODS[state] || MOODS.idle;
}

export function approachMood(current, target, dt) {
  const k = 1 - Math.exp(-Math.max(dt, 0) * 2.1);
  return {
    energy: current.energy + (target.energy - current.energy) * k,
    focus: current.focus + (target.focus - current.focus) * k,
    voice: current.voice + (target.voice - current.voice) * k,
    flow: current.flow + (target.flow - current.flow) * k,
  };
}

export function livingBreath(time, energy, voice) {
  const a = Math.sin(time * 0.29);
  const b = Math.sin(time * 0.163 + 1.9);
  const c = Math.sin(time * 0.47 + a * 0.85);
  const d = Math.sin(time * 0.083 + 3.4);
  const e = Math.sin(time * 0.71 + b * 1.2) * voice;
  const amp = 0.05 + energy * 0.018 + voice * 0.012;
  return 1 + amp * (0.6 * a + 0.24 * b + 0.18 * c + 0.1 * d + 0.2 * e);
}

function mulberry32(seed) {
  let a = seed >>> 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

function smoother(edge0, edge1, value) {
  const t = clamp((value - edge0) / (edge1 - edge0), 0, 1);
  return t * t * (3 - 2 * t);
}

function mix(a, b, t) {
  return a + (b - a) * t;
}

const ORBIT_BANDS = [
  { n: 11, r0: 0.54, r1: 0.64, s0: 0.04, s1: 0.11, a0: 0.28, a1: 0.62, z0: 4.6, z1: 7.2 },
  { n: 14, r0: 0.66, r1: 0.76, s0: 0.055, s1: 0.18, a0: 0.2, a1: 0.5, z0: 3.8, z1: 6.2 },
  { n: 9, r0: 0.78, r1: 0.9, s0: 0.028, s1: 0.09, a0: 0.14, a1: 0.36, z0: 3.2, z1: 5.2 },
];

const FREE_BANDS = [
  { n: 8, d0: 0.2, d1: 0.55, a0: 0.035, a1: 0.09, z0: 5.4, z1: 9.0, alpha0: 0.16, alpha1: 0.4 },
  { n: 16, d0: 0.5, d1: 0.92, a0: 0.025, a1: 0.07, z0: 4.2, z1: 8.0, alpha0: 0.12, alpha1: 0.34 },
];

function orbitParticle(rand, band) {
  return {
    kind: "orbit",
    radius: mix(band.r0, band.r1, rand()),
    speed: mix(band.s0, band.s1, rand()),
    incline: rand() * Math.PI,
    tilt: rand() * Math.PI,
    wobble: 0.03 + rand() * 0.045,
    wobbleFreq: 0.15 + rand() * 0.45,
    phase: rand() * Math.PI * 2,
    angle: rand() * Math.PI * 2,
    dir: rand() < 0.5 ? -1 : 1,
    size: mix(band.z0, band.z1, rand()),
    baseAlpha: mix(band.a0, band.a1, rand()),
    tint: rand(),
    twinkle: 0.12 + rand() * 0.38,
    x: 0,
    y: CENTER.y,
    z: 0,
    alpha: 0,
  };
}

function freeParticle(rand, band) {
  const dist = mix(band.d0, band.d1, rand());
  const theta = rand() * Math.PI * 2;
  const phi = Math.acos(2 * rand() - 1);
  const homeX = Math.sin(phi) * Math.cos(theta) * dist;
  const homeY = Math.cos(phi) * dist + CENTER.y;
  const homeZ = Math.sin(phi) * Math.sin(theta) * dist;
  return {
    kind: "free",
    homeX,
    homeY,
    homeZ,
    amp: mix(band.a0, band.a1, rand()),
    f1: 0.07 + rand() * 0.34,
    f2: 0.05 + rand() * 0.29,
    f3: 0.04 + rand() * 0.22,
    phase: rand() * Math.PI * 2,
    size: mix(band.z0, band.z1, rand()),
    baseAlpha: mix(band.alpha0, band.alpha1, rand()),
    tint: rand(),
    twinkle: 0.1 + rand() * 0.4,
    x: homeX,
    y: homeY,
    z: homeZ,
    alpha: 0,
  };
}

function placeOrbit(particle, time, dt, mood, breath) {
  const tempo = 0.82 + mood.flow * 0.28;
  const uneven = 1 + 0.32 * Math.sin(particle.angle * 2 + particle.phase);
  particle.angle += particle.dir * particle.speed * tempo * uneven * dt;
  const wobble =
    Math.sin(time * particle.wobbleFreq + particle.phase) * particle.wobble +
    Math.sin(time * particle.wobbleFreq * 0.41 + particle.phase * 1.7) *
      particle.wobble *
      0.45;
  const radius = particle.radius * (0.94 + 0.06 * breath) * (1 + wobble);
  const x = Math.cos(particle.angle) * radius;
  const y = Math.sin(particle.angle) * Math.cos(particle.incline) * radius;
  const z = Math.sin(particle.angle) * Math.sin(particle.incline) * radius;
  const c = Math.cos(particle.tilt);
  const s = Math.sin(particle.tilt);
  particle.x = x * c - z * s + CENTER.x;
  particle.y = y + CENTER.y;
  particle.z = x * s + z * c + CENTER.z;
}

function placeFree(particle, time, dt, mood) {
  const tempo = 0.78 + mood.flow * 0.36;
  particle.x += Math.sin(time * particle.f1 + particle.phase) * particle.amp * tempo * dt;
  particle.y += Math.cos(time * particle.f2 + particle.phase * 1.3) * particle.amp * tempo * dt;
  particle.z += Math.sin(time * particle.f3 + particle.phase * 0.7) * particle.amp * 0.75 * tempo * dt;
  particle.x += (particle.homeX - particle.x) * 0.22 * dt;
  particle.y += (particle.homeY - particle.y) * 0.22 * dt;
  particle.z += (particle.homeZ - particle.z) * 0.22 * dt;
  const ox = particle.x - CENTER.x;
  const oy = particle.y - CENTER.y;
  const oz = particle.z - CENTER.z;
  const reach = Math.hypot(ox, oy, oz);
  if (reach > 1.08) {
    const pull = ((reach - 1.08) * 1.4 * dt) / reach;
    particle.x -= ox * pull;
    particle.y -= oy * pull;
    particle.z -= oz * pull;
  }
}

function shadeAlpha(particle, time, mood, breath) {
  const twinkle = 0.62 + 0.38 * (0.5 + 0.5 * Math.sin(time * particle.twinkle + particle.phase));
  const presence = 0.78 + 0.28 * mood.energy;
  let alpha = particle.baseAlpha * twinkle * presence;
  const ox = particle.x - CENTER.x;
  const oy = particle.y - CENTER.y;
  const flat = Math.hypot(ox, oy);
  const radius = BODY_RADIUS * breath;
  if (flat < radius * 1.04) {
    const clamped = Math.min(flat, radius * 0.999);
    const frontZ = Math.sqrt(Math.max(radius * radius - clamped * clamped, 0));
    const depth = frontZ - (particle.z - CENTER.z);
    const hidden = smoother(-0.01, 0.07, depth);
    const limb = 1 - smoother(radius * 0.88, radius * 1.04, flat);
    alpha *= 1 - hidden * limb;
  }
  particle.alpha = alpha;
}

export function createField(seed = 0x5a17c0de) {
  const rand = mulberry32(seed);
  const field = { orbit: [], free: [] };
  for (const band of ORBIT_BANDS) {
    for (let i = 0; i < band.n; i++) field.orbit.push(orbitParticle(rand, band));
  }
  for (const band of FREE_BANDS) {
    for (let i = 0; i < band.n; i++) field.free.push(freeParticle(rand, band));
  }
  stepField(field, 0, 0, MOODS.idle, 1);
  return field;
}

export function stepField(field, time, dt, mood, breath) {
  const step = Number.isFinite(dt) ? dt : 0;
  for (const particle of field.orbit) {
    placeOrbit(particle, time, step, mood, breath);
    shadeAlpha(particle, time, mood, breath);
  }
  for (const particle of field.free) {
    placeFree(particle, time, step, mood);
    shadeAlpha(particle, time, mood, breath);
  }
}
