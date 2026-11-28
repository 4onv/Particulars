/* A folded steel strip is described by its neutral axis, thickness and punched holes.
   Only the entry page uses the renderer. The original still remains available without WebGL. */
(() => {
  const figure = document.querySelector("[data-bracket-viewer]");
  if (!figure) return;
  const canvas = figure.querySelector("canvas");
  const controls = figure.querySelector(".bracket-controls");
  const hint = figure.querySelector(".bracket-hint");
  const radians = Math.PI / 180;
  const initialYaw = 42 * radians;
  let yaw = initialYaw;
  let frame = 0;
  let pointer = null;
  let lastX = 0;
  let render;

  const vertex = `
    attribute vec2 aPosition;
    void main() { gl_Position = vec4(aPosition, 0., 1.); }
  `;
  const fragment = `
    precision highp float;
    uniform vec2 uSize;
    uniform float uYaw;
    const float PI = 3.14159265;

    float roundedRect(vec2 p, vec2 extent, float r) {
      vec2 q = abs(p) - extent + r;
      return length(max(q, 0.)) + min(max(q.x, q.y), 0.) - r;
    }

    // Map an upright leg, a quarter-cylinder bend, and a horizontal foot
    // into one continuous strip. s is distance along that unfolded sheet.
    void stripCoords(vec3 p, out float s, out float across) {
      const float radius = .24;
      vec2 d = p.zy - vec2(-.67, .31);
      if (d.x < 0. && d.y < 0.) {
        s = -radius * atan(-d.x, -d.y);
        across = radius - length(d);
      } else if (d.x >= 0. && (d.y <= 0. || d.y < d.x)) {
        s = d.x;
        across = radius + d.y;
      } else {
        s = -(radius * .5 * PI + d.y);
        across = radius + d.x;
      }
    }

    float bracket(vec3 p) {
      float s, across;
      stripCoords(p, s, across);
      const float bead = .024;
      // The rectangle follows the bend; free ends have radiused corners.
      float profile = roundedRect(vec2(p.x, s + .25), vec2(.89, 2.23), .185);
      float slot = length(vec2(p.x, max(abs(s + 1.67) - .38, 0.))) - .176;
      float hole1 = length(vec2(p.x + .48, s - 1.68)) - .133;
      float hole2 = length(vec2(p.x, s - 1.14)) - .158;
      float hole3 = length(vec2(p.x - .48, s - .60)) - .133;
      profile = max(profile, -min(slot, min(hole1, min(hole2, hole3))));
      vec2 edge = vec2(profile, abs(across) - .067) + bead;
      return length(max(edge, 0.)) + min(max(edge.x, edge.y), 0.) - bead;
    }

    vec3 surfaceNormal(vec3 p) {
      const vec2 e = vec2(.0007, 0.);
      return normalize(vec3(bracket(p + e.xyy) - bracket(p - e.xyy),
                            bracket(p + e.yxy) - bracket(p - e.yxy),
                            bracket(p + e.yyx) - bracket(p - e.yyx)));
    }

    float grain(vec2 uv) {
      vec2 cell = floor(uv);
      vec2 f = fract(uv);
      f = f * f * (3. - 2. * f);
      vec4 n = fract(sin(dot(cell, vec2(27.13, 91.17)) + vec4(0., 27.13, 91.17, 118.30)) * 4375.13);
      return mix(mix(n.x, n.y, f.x), mix(n.z, n.w, f.x), f.y) - .5;
    }

    // Fixed softboxes and dark flags make the metal catch light as it turns.
    vec3 studio(vec3 r, vec3 p) {
      vec3 color = mix(vec3(.075,.079,.084), vec3(.54,.55,.55), smoothstep(-.18,.95,r.y));
      float side = smoothstep(-.48,.2,r.x) * (1. - smoothstep(.45,.93,r.x));
      float strip = exp(-pow((r.z + .39 + r.x * .44) / .45, 2.));
      color += vec3(.59,.57,.52) * side * smoothstep(-.5,.85,r.y);
      color += vec3(.53,.55,.57) * strip * smoothstep(-.50,.08,r.y);
      color += vec3(.37,.34,.29) * smoothstep(.1,.92,-r.x) * smoothstep(-.6,.7,r.z);
      if (r.z > .06) {
        vec2 hit = p.xy + r.xy * ((2.2 - p.z) / r.z);
        float card = smoothstep(-3.2, -1.4, hit.x) * (1. - smoothstep(-.4, 1.1, hit.x));
        card *= smoothstep(-3.5, -1., hit.y) * (1. - smoothstep(2.2, 3.5, hit.y));
        color += vec3(.37, .36, .33) * card;
      }
      return color;
    }

    void main() {
      vec2 uv = (gl_FragCoord.xy - .5 * uSize) / uSize.y;
      const float tilt = .425;
      float yaw = uYaw;
      vec3 towardEye = vec3(sin(yaw)*cos(tilt), sin(tilt), cos(yaw)*cos(tilt));
      vec3 right = vec3(cos(yaw), 0., -sin(yaw));
      vec3 up = cross(towardEye, right);
      vec3 target = vec3(0., 1.10, -.09);
      vec3 eye = target + 8.0 * towardEye;
      vec3 ray = normalize(-towardEye + (right * uv.x + up * (uv.y - .036)) * .474);
      vec3 p;
      float dist = 5.7;
      float stepLength = 1.;
      for (int i = 0; i < 82; i++) {
        p = eye + dist * ray;
        stepLength = bracket(p);
        if (stepLength < .0014 || dist > 10.5) break;
        dist += max(.0012, stepLength * .90);
      }
      if (stepLength >= .0014) { gl_FragColor = vec4(0.); return; }
      vec3 n = surfaceNormal(p);
      float s, across;
      stripCoords(p, s, across);
      float brushing = grain(vec2(p.x*325., s*3.7)) * .042
                     + grain(vec2(p.x*153., s*6.3)) * .024;
      n = normalize(n + vec3(brushing * .28, 0., 0.));
      vec3 reflected = reflect(ray, n);
      float a = yaw - .7330383;
      mat2 objectTurn = mat2(cos(a), sin(a), -sin(a), cos(a));
      reflected.xz = objectTurn * reflected.xz;
      vec3 studioPoint = p;
      studioPoint.xz = objectTurn * p.xz;
      vec3 metal = studio(reflected, studioPoint);
      float occlusion = 0.;
      for (int j = 1; j <= 4; j++) {
        float t = .07 * float(j*j);
        occlusion += max(0., t - bracket(p + n * t)) / (t * (2. + float(j)));
      }
      float grazing = pow(1. - max(0., dot(-ray,n)), 3.);
      metal *= (1. - min(.49, occlusion * .70));
      metal += vec3(brushing + grazing*.07 + .045);
      gl_FragColor = vec4(clamp(metal, 0., 1.), 1.);
    }
  `;

  function renderer(gl) {
    const program = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error("Shader unavailable");
      gl.attachShader(program, shader);
      gl.deleteShader(shader);
    }
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error("Renderer unavailable");
    gl.useProgram(program);
    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const position = gl.getAttribLocation(program, "aPosition");
    gl.enableVertexAttribArray(position);
    gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);
    const size = gl.getUniformLocation(program, "uSize");
    const angle = gl.getUniformLocation(program, "uYaw");
    return () => {
      const scale = Math.min(Math.max(1.25, window.devicePixelRatio || 1), 1.6, 780 / Math.max(1, canvas.clientWidth));
      const width = Math.max(1, Math.round(canvas.clientWidth * scale));
      const height = Math.max(1, Math.round(canvas.clientHeight * scale));
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width;
        canvas.height = height;
      }
      gl.viewport(0, 0, width, height);
      gl.uniform2f(size, width, height);
      gl.uniform1f(angle, yaw);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    };
  }

  function draw() {
    if (!render || frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      render?.();
    });
  }

  function turn(degrees) {
    yaw = (yaw + degrees * radians) % (2 * Math.PI);
    draw();
  }

  function enable(enabled) {
    figure.toggleAttribute("data-ready", enabled);
    canvas.hidden = controls.hidden = hint.hidden = !enabled;
  }

  function initialize() {
    try {
      const gl = canvas.getContext("webgl", {alpha: true, antialias: false, depth: false, stencil: false});
      if (!gl) return;
      render = renderer(gl);
      enable(true);
      draw();
    } catch { enable(false); }
  }

  canvas.addEventListener("webglcontextlost", event => {
    event.preventDefault();
    render = null;
    enable(false);
  });
  canvas.addEventListener("webglcontextrestored", initialize);
  canvas.addEventListener("pointerdown", event => {
    if (pointer !== null || !event.isPrimary || event.button !== 0) return;
    pointer = event.pointerId;
    lastX = event.clientX;
    canvas.setPointerCapture(pointer);
    canvas.classList.add("is-turning");
  });
  canvas.addEventListener("pointermove", event => {
    if (event.pointerId !== pointer) return;
    turn((event.clientX - lastX) * 270 / Math.max(100, canvas.clientWidth));
    lastX = event.clientX;
  });
  canvas.addEventListener("lostpointercapture", () => {
    pointer = null;
    canvas.classList.remove("is-turning");
  });
  controls.addEventListener("click", event => {
    const button = event.target.closest("button[data-turn]");
    if (button) turn(Number(button.dataset.turn) * 30);
  });
  controls.addEventListener("keydown", event => {
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      turn(event.key === "ArrowLeft" ? -15 : 15);
    } else if (event.key === "Home") {
      event.preventDefault();
      yaw = initialYaw;
      draw();
    }
  });
  new ResizeObserver(draw).observe(figure);
  initialize();
})();
