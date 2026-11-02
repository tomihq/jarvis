import { useEffect, useRef, useState } from "react";

import {
  BODY_RADIUS,
  CAMERA_Z,
  CENTER,
  FOCAL,
  approachMood,
  createField,
  livingBreath,
  moodFor,
  stepField,
} from "./orb/motion.js";

const ORB_VERT = `#version 300 es
void main() {
  vec2 pos = vec2(-1.0, -1.0);
  if (gl_VertexID == 1) pos = vec2(3.0, -1.0);
  else if (gl_VertexID == 2) pos = vec2(-1.0, 3.0);
  gl_Position = vec4(pos, 0.0, 1.0);
}
`;

const ORB_FRAG = `#version 300 es
precision highp float;

uniform vec2 uResolution;
uniform float uTime;
uniform float uBreath;
uniform float uRadius;
uniform float uEnergy;
uniform float uFocus;
uniform float uVoice;
uniform float uFlow;
uniform vec3 uCenter;
uniform float uCamera;
uniform float uFocal;
uniform highp sampler3D uNoise;

out vec4 fragColor;

float fbm(vec3 p) {
  float a = texture(uNoise, p).r;
  float b = texture(uNoise, p * 2.03 + vec3(0.17, 0.29, 0.11)).r;
  return a * 0.62 + b * 0.38;
}

float disp(vec3 p) {
  vec3 r = p - uCenter;
  float len = length(r);
  vec3 sn = r / max(len, 0.0008);
  float wob = 0.9 + 0.1 * sin(uTime * 0.053);
  vec3 scroll = vec3(uTime * 0.023, uTime * 0.015, -uTime * 0.019) * uFlow * wob;
  float lobe = texture(uNoise, sn * 1.7 + scroll * 0.42).r;
  float mid = texture(uNoise, sn * 3.3 + scroll + vec3(0.31, 0.17, 0.08)).r;
  float fine = texture(uNoise, sn * 6.4 - scroll.yzx).r;
  float amount = (lobe - 0.5) * 0.058 + (mid - 0.5) * 0.03 + (fine - 0.5) * 0.014;
  return amount * (0.78 + 0.48 * uEnergy);
}

void main() {
  vec2 uv = (gl_FragCoord.xy - 0.5 * uResolution) / uResolution.y;
  vec3 ro = vec3(0.0, 0.0, uCamera);
  vec3 rd = normalize(vec3(uv, -uFocal));
  float rad = uRadius * uBreath;
  vec3 oc = ro - uCenter;
  float b = dot(oc, rd);
  float bound = rad + 0.14;
  float hb = b * b - (dot(oc, oc) - bound * bound);

  float tc = max(-b, 0.0);
  vec3 closest = ro + rd * tc;
  float distC = length(closest - uCenter);
  float outside = smoothstep(rad * 0.9, rad * 1.08, distC);
  float aura = exp(-pow((distC - rad * 0.98) * 3.15, 2.0));
  float ambMask = exp(-pow(distC * 1.35, 2.0));
  ambMask *= smoothstep(rad * 0.28, rad * 1.25, distC);
  float sky = clamp(0.32 + (closest.y - uCenter.y) * 1.15, 0.0, 1.0);
  vec3 haloRgb = mix(vec3(0.12, 0.34, 0.70), vec3(0.55, 0.88, 1.0), sky);
  vec3 ambRgb = mix(vec3(0.07, 0.18, 0.40), vec3(0.18, 0.44, 0.76), sky);
  float haloA = aura * outside * (0.34 + 0.1 * uEnergy);
  float ambA = ambMask * 0.16;

  vec3 acc = ambRgb * ambA;
  float cov = ambA;
  acc += haloRgb * haloA * (1.0 - cov);
  cov += haloA * (1.0 - cov);

  if (hb > 0.0) {
    float h = b * b - (dot(oc, oc) - rad * rad);
    float tHit = h > 0.0 ? -b - sqrt(h) : -b;
    bool surfaced = h > 0.0;
    if (surfaced) {
      for (int i = 0; i < 3; i++) {
        vec3 sp = ro + rd * tHit;
        float target = rad + disp(sp);
        float h2 = b * b - (dot(oc, oc) - target * target);
        if (h2 <= 0.00001) {
          surfaced = false;
          break;
        }
        tHit = -b - sqrt(h2);
      }
    }

    float approach = sqrt(max(dot(oc, oc) - b * b, 0.0));
    vec3 radial = closest - uCenter;
    vec3 sn = radial / max(length(radial), 0.0008);
    float local = rad + disp(uCenter + sn * rad);
    float edge = 1.0 - smoothstep(local - 0.004, local + 0.032, approach);

    if (edge > 0.012) {
      vec3 pos = surfaced ? ro + rd * max(tHit, 0.0) : uCenter + sn * local;
      float e = 0.014;
      float f0 = length(pos - uCenter) - rad - disp(pos);
      vec3 nRaw = vec3(
        (length(pos + vec3(e, 0.0, 0.0) - uCenter) - rad - disp(pos + vec3(e, 0.0, 0.0))) - f0,
        (length(pos + vec3(0.0, e, 0.0) - uCenter) - rad - disp(pos + vec3(0.0, e, 0.0))) - f0,
        (length(pos + vec3(0.0, 0.0, e) - uCenter) - rad - disp(pos + vec3(0.0, 0.0, e))) - f0
      );
      float nLen = length(nRaw);
      vec3 n = nLen > 0.0001 ? nRaw / nLen : sn;

      float ndv = clamp(dot(n, -rd), 0.0, 1.0);
      float fres = pow(1.0 - ndv, 1.75);
      vec3 key = normalize(vec3(
        0.28 + 0.22 * sin(uTime * 0.11),
        0.66 + 0.08 * cos(uTime * 0.07),
        0.48 + 0.16 * cos(uTime * 0.09)
      ));
      float wrap = clamp(dot(n, key) * 0.32 + 0.76, 0.0, 1.0);
      float spec = pow(clamp(dot(reflect(-key, n), -rd), 0.0, 1.0), 28.0);

      float drift = 0.9 + 0.1 * sin(uTime * 0.067);
      vec3 innerScroll = vec3(-uTime * 0.037, uTime * 0.026, uTime * 0.018) * uFlow * drift;
      vec3 heart = uCenter + 0.08 * vec3(
        sin(uTime * 0.17 + 0.5),
        cos(uTime * 0.13),
        sin(uTime * 0.11 + 1.6)
      );
      float tBack = -b + sqrt(max(b * b - (dot(oc, oc) - rad * rad), 0.0));
      float span = max(tBack - max(tHit, 0.0), 0.05);
      float march = span / 12.0;
      vec3 vol = vec3(0.0);
      float absorb = 1.0;
      float inhale = clamp((uBreath - 0.97) / 0.09, 0.0, 1.0);

      for (int i = 0; i < 12; i++) {
        if (absorb < 0.03) break;
        float travel = march * (float(i) + 0.5);
        vec3 q = ro + rd * (max(tHit, 0.0) + travel);
        float n1 = fbm(q * 6.5 + innerScroll);
        float n2 = fbm(q * 11.0 - innerScroll.zxy * 1.2 + vec3(1.7, 0.4, 0.2));
        float field = n1 * 0.62 + n2 * 0.38;
        float filament = smoothstep(0.52, 0.84, n1 * n2 * 1.85);
        float pulse = exp(-length(q - heart) * 12.0);
        vec3 emit = mix(vec3(0.02, 0.10, 0.28), vec3(0.16, 0.55, 0.98), field);
        emit = mix(emit, vec3(0.84, 0.96, 1.0), filament * (0.55 + 0.35 * uVoice));
        emit += vec3(0.55, 0.86, 1.0) * pulse * (0.28 + 0.5 * uVoice + 0.12 * uEnergy);
        float depthT = clamp(travel / span, 0.0, 1.0);
        emit *= mix(vec3(1.0), vec3(0.40, 0.66, 1.0), depthT);
        emit *= (1.0 - depthT * 0.4) * (0.9 + 0.22 * inhale);
        emit = emit / (1.0 + emit * 0.38);
        float dens = (0.09 + filament * 0.2 + pulse * 0.18) * (0.85 + 0.32 * uEnergy);
        float sampleA = 1.0 - exp(-dens * march * 22.0);
        vol += emit * sampleA * absorb;
        absorb *= 1.0 - sampleA;
      }

      vec3 skin = mix(vec3(0.03, 0.18, 0.46), vec3(0.70, 0.93, 1.0), fres);
      skin += vec3(0.85, 0.96, 1.0) * spec * (0.14 + 0.2 * uVoice);
      skin *= 0.86 + 0.2 * wrap;
      skin = skin / (1.0 + skin * 0.32);
      float fine = texture(uNoise, pos * 9.0 + innerScroll).r;
      float skinA = (0.12 + 0.66 * fres) * (0.86 + 0.14 * uFocus);
      skinA *= 0.93 + 0.07 * (fine - 0.5) * 2.0;

      float volA = 1.0 - absorb;
      float rimA = pow(fres, 1.45) * (0.34 + 0.22 * uFocus);
      vec3 body = skin * skinA + vol * (1.0 - skinA);
      body += vec3(0.62, 0.91, 1.0) * rimA;
      float bodyA = skinA + volA * (1.0 - skinA);
      bodyA = clamp(bodyA + rimA * (1.0 - bodyA), 0.0, 0.96);
      body *= edge;
      bodyA *= edge;
      bodyA = clamp(bodyA, 0.0, 0.94);
      acc += body * (1.0 - cov);
      cov += bodyA * (1.0 - cov);
    }
  }

  float vignette = 1.0 - smoothstep(0.6, 0.84, length(uv));
  acc = min(acc * vignette, vec3(1.0));
  cov = clamp(cov * vignette, 0.0, 1.0);
  fragColor = vec4(acc, cov);
}
`;

const DUST_VERT = `#version 300 es
layout(location = 0) in vec3 aPos;
layout(location = 1) in float aSize;
layout(location = 2) in float aAlpha;
layout(location = 3) in float aTint;

uniform vec2 uResolution;
uniform float uCamera;
uniform float uFocal;
uniform float uPixel;
uniform float uMaxPoint;

out float vAlpha;
out float vTint;

void main() {
  vec3 rel = aPos - vec3(0.0, 0.0, uCamera);
  vec2 uv = rel.xy * (-uFocal / rel.z);
  float aspect = uResolution.x / max(uResolution.y, 1.0);
  gl_Position = vec4(uv.x * 2.0 / aspect, uv.y * 2.0, 0.0, 1.0);
  float dist = max(uCamera - aPos.z, 0.35);
  gl_PointSize = clamp(aSize * uPixel * (uCamera / dist), 1.0, uMaxPoint);
  float fade = 1.0 - smoothstep(0.46, 0.64, length(uv));
  vAlpha = aAlpha * fade;
  vTint = aTint;
}
`;

const DUST_FRAG = `#version 300 es
precision highp float;

in float vAlpha;
in float vTint;
out vec4 fragColor;

void main() {
  vec2 p = gl_PointCoord * 2.0 - 1.0;
  float r2 = dot(p, p);
  if (r2 > 1.0) discard;
  float core = exp(-r2 * 5.2);
  float glow = exp(-r2 * 1.35);
  float alpha = (glow * 0.42 + core) * vAlpha;
  vec3 col = mix(vec3(0.28, 0.62, 1.0), vec3(0.90, 0.97, 1.0), vTint);
  col = mix(col, vec3(1.0), core * 0.35);
  fragColor = vec4(col * alpha, alpha);
}
`;

function compile(gl, type, source, name) {
  const shader = gl.createShader(type);
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    const log = (gl.getShaderInfoLog(shader) || "shader compile failed").trim();
    gl.deleteShader(shader);
    throw new Error(`${name}: ${log}`);
  }
  return shader;
}

function link(gl, vertSource, fragSource, name) {
  const program = gl.createProgram();
  const vert = compile(gl, gl.VERTEX_SHADER, vertSource, `${name} vertex`);
  const frag = compile(gl, gl.FRAGMENT_SHADER, fragSource, `${name} fragment`);
  gl.attachShader(program, vert);
  gl.attachShader(program, frag);
  gl.linkProgram(program);
  gl.deleteShader(vert);
  gl.deleteShader(frag);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    const log = (gl.getProgramInfoLog(program) || "program link failed").trim();
    gl.deleteProgram(program);
    throw new Error(`${name} link: ${log}`);
  }
  return program;
}

function noiseTexture(gl) {
  const size = 32;
  const data = new Uint8Array(size * size * size);
  let seed = 0x51ed1e;
  for (let i = 0; i < data.length; i++) {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    data[i] = seed >>> 24;
  }
  const texture = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_3D, texture);
  gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
  gl.texImage3D(
    gl.TEXTURE_3D,
    0,
    gl.R8,
    size,
    size,
    size,
    0,
    gl.RED,
    gl.UNSIGNED_BYTE,
    data,
  );
  gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_S, gl.REPEAT);
  gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_T, gl.REPEAT);
  gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_R, gl.REPEAT);
  gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_BASE_LEVEL, 0);
  gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MAX_LEVEL, 0);
  return texture;
}

function mountOrb(canvas, { stateRef, reducedRef, onFallback }) {
  const gl = canvas.getContext("webgl2", {
    alpha: true,
    premultipliedAlpha: true,
    antialias: false,
    depth: false,
    stencil: false,
    powerPreference: "low-power",
  });
  if (!gl) throw new Error("webgl2 unavailable");

  const resources = [];
  const track = (kind, value) => {
    resources.push([kind, value]);
    return value;
  };

  try {
    const orb = track("program", link(gl, ORB_VERT, ORB_FRAG, "orb"));
    const dust = track("program", link(gl, DUST_VERT, DUST_FRAG, "dust"));
    const noise = track("texture", noiseTexture(gl));
    const vao = track("vao", gl.createVertexArray());
    const dustVao = track("vao", gl.createVertexArray());
    const buffer = track("buffer", gl.createBuffer());
    const field = createField();
    const motes = [...field.orbit, ...field.free];
    const order = motes.map((_, index) => index);
    const packed = new Float32Array(motes.length * 6);

    gl.bindVertexArray(dustVao);
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, packed.byteLength, gl.DYNAMIC_DRAW);
    const stride = 24;
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, stride, 0);
    gl.enableVertexAttribArray(1);
    gl.vertexAttribPointer(1, 1, gl.FLOAT, false, stride, 12);
    gl.enableVertexAttribArray(2);
    gl.vertexAttribPointer(2, 1, gl.FLOAT, false, stride, 16);
    gl.enableVertexAttribArray(3);
    gl.vertexAttribPointer(3, 1, gl.FLOAT, false, stride, 20);
    gl.bindVertexArray(null);

    const orbLoc = {
      resolution: gl.getUniformLocation(orb, "uResolution"),
      time: gl.getUniformLocation(orb, "uTime"),
      breath: gl.getUniformLocation(orb, "uBreath"),
      radius: gl.getUniformLocation(orb, "uRadius"),
      energy: gl.getUniformLocation(orb, "uEnergy"),
      focus: gl.getUniformLocation(orb, "uFocus"),
      voice: gl.getUniformLocation(orb, "uVoice"),
      flow: gl.getUniformLocation(orb, "uFlow"),
      center: gl.getUniformLocation(orb, "uCenter"),
      camera: gl.getUniformLocation(orb, "uCamera"),
      focal: gl.getUniformLocation(orb, "uFocal"),
      noise: gl.getUniformLocation(orb, "uNoise"),
    };
    const dustLoc = {
      resolution: gl.getUniformLocation(dust, "uResolution"),
      camera: gl.getUniformLocation(dust, "uCamera"),
      focal: gl.getUniformLocation(dust, "uFocal"),
      pixel: gl.getUniformLocation(dust, "uPixel"),
      maxPoint: gl.getUniformLocation(dust, "uMaxPoint"),
    };
    const pointRange = gl.getParameter(gl.ALIASED_POINT_SIZE_RANGE);
    const maxPoint = pointRange ? pointRange[1] : 64;

    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.clearColor(0, 0, 0, 0);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_3D, noise);

    let viewW = 0;
    let viewH = 0;
    let pixel = 1;
    let mood = { ...moodFor("idle") };
    let clock = 0;
    let last = performance.now();
    let frame = 0;
    const stillTime = 18;

    function resize() {
      const rect = canvas.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const width = Math.max(2, Math.round(rect.width * dpr));
      const height = Math.max(2, Math.round(rect.height * dpr));
      pixel = dpr;
      if (width !== viewW || height !== viewH) {
        viewW = width;
        viewH = height;
        canvas.width = width;
        canvas.height = height;
      }
      gl.viewport(0, 0, viewW, viewH);
    }

    function draw(now, frozen) {
      resize();
      if (viewW < 2 || viewH < 2) return;
      const dt = frozen ? 0 : Math.min(0.033, Math.max(0, (now - last) / 1000));
      last = now;
      if (!frozen) clock += dt;
      const time = frozen ? stillTime : clock;
      const target = moodFor(stateRef.current);
      mood = frozen ? { ...target } : approachMood(mood, target, dt);
      const breath = livingBreath(time, mood.energy, mood.voice);
      stepField(field, time, frozen ? 0 : dt, mood, breath);

      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.useProgram(orb);
      gl.uniform2f(orbLoc.resolution, viewW, viewH);
      gl.uniform1f(orbLoc.time, time);
      gl.uniform1f(orbLoc.breath, breath);
      gl.uniform1f(orbLoc.radius, BODY_RADIUS);
      gl.uniform1f(orbLoc.energy, mood.energy);
      gl.uniform1f(orbLoc.focus, mood.focus);
      gl.uniform1f(orbLoc.voice, mood.voice);
      gl.uniform1f(orbLoc.flow, mood.flow);
      gl.uniform3f(orbLoc.center, CENTER.x, CENTER.y, CENTER.z);
      gl.uniform1f(orbLoc.camera, CAMERA_Z);
      gl.uniform1f(orbLoc.focal, FOCAL);
      gl.uniform1i(orbLoc.noise, 0);
      gl.bindVertexArray(vao);
      gl.drawArrays(gl.TRIANGLES, 0, 3);

      order.sort((a, b) => motes[a].z - motes[b].z);
      let offset = 0;
      for (const index of order) {
        const mote = motes[index];
        packed[offset++] = mote.x;
        packed[offset++] = mote.y;
        packed[offset++] = mote.z;
        packed[offset++] = mote.size;
        packed[offset++] = mote.alpha;
        packed[offset++] = mote.tint;
      }
      gl.useProgram(dust);
      gl.uniform2f(dustLoc.resolution, viewW, viewH);
      gl.uniform1f(dustLoc.camera, CAMERA_Z);
      gl.uniform1f(dustLoc.focal, FOCAL);
      gl.uniform1f(dustLoc.pixel, pixel);
      gl.uniform1f(dustLoc.maxPoint, maxPoint);
      gl.bindVertexArray(dustVao);
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, packed);
      gl.drawArrays(gl.POINTS, 0, motes.length);
      gl.bindVertexArray(null);
    }

    function loop(now) {
      if (reducedRef.current) return;
      draw(now, false);
      frame = requestAnimationFrame(loop);
    }

    function poke() {
      if (reducedRef.current) draw(performance.now(), true);
    }

    const observer = new ResizeObserver(() => {
      if (reducedRef.current) poke();
    });
    observer.observe(canvas.parentElement || canvas);
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    const onMotion = () => {
      reducedRef.current = motion.matches;
      if (motion.matches) {
        cancelAnimationFrame(frame);
        poke();
      } else {
        last = performance.now();
        frame = requestAnimationFrame(loop);
      }
    };
    motion.addEventListener("change", onMotion);
    reducedRef.current = motion.matches;
    if (motion.matches) poke();
    else frame = requestAnimationFrame(loop);

    return {
      poke,
      destroy() {
        cancelAnimationFrame(frame);
        observer.disconnect();
        motion.removeEventListener("change", onMotion);
        for (const [kind, value] of resources) {
          if (kind === "program") gl.deleteProgram(value);
          else if (kind === "texture") gl.deleteTexture(value);
          else if (kind === "vao") gl.deleteVertexArray(value);
          else if (kind === "buffer") gl.deleteBuffer(value);
        }
        gl.getExtension("WEBGL_lose_context")?.loseContext();
      },
    };
  } catch (error) {
    console.error(error);
    canvas.dataset.orbError = String(error && error.message ? error.message : error);
    onFallback();
    for (const [kind, value] of resources) {
      if (kind === "program") gl.deleteProgram(value);
      else if (kind === "texture") gl.deleteTexture(value);
      else if (kind === "vao") gl.deleteVertexArray(value);
      else if (kind === "buffer") gl.deleteBuffer(value);
    }
    return { poke() {}, destroy() {} };
  }
}

export function Orb({ state, label }) {
  const canvasRef = useRef(null);
  const stateRef = useRef(state);
  const reducedRef = useRef(false);
  const apiRef = useRef(null);
  const [fallback, setFallback] = useState(false);
  stateRef.current = state;

  useEffect(() => {
    apiRef.current?.poke();
  }, [state]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const api = mountOrb(canvas, {
      stateRef,
      reducedRef,
      onFallback: () => setFallback(true),
    });
    apiRef.current = api;
    return () => {
      api.destroy();
      if (apiRef.current === api) apiRef.current = null;
    };
  }, []);

  return (
    <div className={fallback ? "orb is-fallback" : "orb"} data-state={state} aria-hidden="true">
      <canvas ref={canvasRef} className="orb-canvas" />
      <p className="orb-label">{label}</p>
    </div>
  );
}
