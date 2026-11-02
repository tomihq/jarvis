import assert from "node:assert/strict";
import test from "node:test";

import {
  BODY_RADIUS,
  CENTER,
  MOODS,
  approachMood,
  createField,
  livingBreath,
  moodFor,
  stepField,
} from "./motion.js";

test("breath stays gentle, smooth, and uneven", () => {
  let prev = livingBreath(0, 0.8, 1);
  let min = prev;
  let max = prev;
  for (let i = 1; i <= 2400; i++) {
    const value = livingBreath(i / 60, 0.8, 1);
    assert.ok(value > 0.88 && value < 1.14);
    assert.ok(Math.abs(value - prev) < 0.004);
    prev = value;
    min = Math.min(min, value);
    max = Math.max(max, value);
  }
  assert.ok(max - min > 0.04);

  let repeated = true;
  for (let i = 0; i < 64; i++) {
    const early = livingBreath(i / 8, 0.5, 0);
    const later = livingBreath(20 + i / 8, 0.5, 0);
    if (Math.abs(early - later) > 1e-3) repeated = false;
  }
  assert.equal(repeated, false);
});

test("speech changes the breath without turning it into a tick", () => {
  let diff = 0;
  for (let i = 0; i < 90; i++) {
    const time = i / 3;
    diff = Math.max(
      diff,
      Math.abs(livingBreath(time, 0.5, 1) - livingBreath(time, 0.5, 0)),
    );
  }
  assert.ok(diff > 0.002);
  assert.ok(diff < 0.08);
});

test("mood eases toward the moment", () => {
  assert.ok(MOODS.speaking.voice > MOODS.idle.voice);
  assert.ok(MOODS.thinking.flow > MOODS.idle.flow);
  assert.ok(MOODS.listening.focus > MOODS.idle.focus);
  assert.ok(MOODS.cancelling.energy < MOODS.listening.energy);
  for (const name of ["idle", "listening", "thinking", "speaking", "cancelling"]) {
    assert.equal(moodFor(name), MOODS[name]);
  }

  let mood = { ...MOODS.idle };
  mood = approachMood(mood, MOODS.speaking, 1 / 60);
  assert.ok(mood.voice > MOODS.idle.voice);
  assert.ok(mood.voice < MOODS.speaking.voice);
});

test("particles move on their own and stay with the body", () => {
  const field = createField(1);
  const origin = field.orbit[0].x;
  const freeA = field.free[0].x;
  const freeB = field.free[1].x;
  const radii = [];
  let maxReach = 0;
  for (let i = 0; i < 1200; i++) {
    const time = i / 60;
    stepField(field, time, 1 / 60, MOODS.thinking, livingBreath(time, 0.8, 0));
    for (const particle of [...field.orbit, ...field.free]) {
      maxReach = Math.max(
        maxReach,
        Math.hypot(particle.x - CENTER.x, particle.y - CENTER.y, particle.z - CENTER.z),
      );
    }
    if (i % 30 === 0) {
      radii.push(
        Math.hypot(
          field.orbit[0].x - CENTER.x,
          field.orbit[0].y - CENTER.y,
          field.orbit[0].z - CENTER.z,
        ),
      );
    }
  }
  assert.ok(maxReach < 1.45);
  assert.ok(Math.abs(field.orbit[0].x - origin) > 0.01);
  assert.ok(Math.abs(field.free[0].x - freeA - (field.free[1].x - freeB)) > 0.002);
  assert.ok(Math.max(...radii) - Math.min(...radii) > 0.008);
  assert.ok(new Set(field.orbit.map((particle) => particle.speed.toFixed(4))).size > 8);
});

test("dust behind the body fades and dust beside it stays", () => {
  const behind = {
    orbit: [],
    free: [
      {
        x: 0,
        y: CENTER.y,
        z: -0.25,
        homeX: 0,
        homeY: CENTER.y,
        homeZ: -0.25,
        amp: 0,
        f1: 1,
        f2: 1,
        f3: 1,
        phase: 0,
        twinkle: 0,
        baseAlpha: 1,
        size: 4,
        tint: 1,
      },
    ],
  };
  stepField(behind, 0, 0, MOODS.idle, 1);
  assert.ok(behind.free[0].alpha < 0.08);
  assert.ok(BODY_RADIUS > 0.3);

  const beside = {
    orbit: [],
    free: [
      {
        x: 0.9,
        y: CENTER.y,
        z: 0,
        homeX: 0.9,
        homeY: CENTER.y,
        homeZ: 0,
        amp: 0,
        f1: 1,
        f2: 1,
        f3: 1,
        phase: 0,
        twinkle: 0,
        baseAlpha: 1,
        size: 4,
        tint: 1,
      },
    ],
  };
  stepField(beside, 0, 0, MOODS.idle, 1);
  assert.ok(beside.free[0].alpha > 0.4);
});
