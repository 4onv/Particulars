/* A folded steel strip is described by its neutral axis, thickness and punched holes.
   Only the entry page uses the renderer. The original still remains available without WebGL. */
(() => {
  const figure = document.querySelector("[data-bracket-viewer]");
  if (!figure) return;
  const canvas = figure.querySelector("canvas");
  const controls = figure.querySelector(".bracket-controls");
  const hint = figure.querySelector(".bracket-hint");
  const radians = Math.PI / 180;
  const yaw = 42 * radians, tilt = .425;
  // Columns describe the original three-quarter studio view in model coordinates.
  const home = new Float32Array([
    Math.cos(yaw), 0, -Math.sin(yaw),
    -Math.sin(yaw) * Math.sin(tilt), Math.cos(tilt), -Math.cos(yaw) * Math.sin(tilt),
    Math.sin(yaw) * Math.cos(tilt), Math.sin(tilt), Math.cos(yaw) * Math.cos(tilt)
  ]);
  const view = new Float32Array(9);
  let orientation = [0, 0, 0, 1];
  let frame = 0;
  let pointer = null;
  let lastPoint;
  let render;

  function trackball(clientX, clientY, rect) {
    const radius = Math.max(1, Math.min(rect.width, rect.height) * .46);
    const x = (clientX - rect.left - rect.width / 2) / radius;
    const y = (rect.top + rect.height / 2 - clientY) / radius;
    const r2 = x * x + y * y;
    // Continue onto a hyperbola past the sphere, so an off-centre drag still rolls the part.
    const z = r2 <= .5 ? Math.sqrt(1 - r2) : .5 / Math.sqrt(r2);
    const length = Math.hypot(x, y, z);
    return [x / length, y / length, z / length];
  }

  function rotate(x, y, z, w) {
    // Left-multiply the current orientation by a rotation in screen coordinates.
    const [i, j, k, s] = orientation;
    const next = [w*i + x*s + y*k - z*j, w*j - x*k + y*s + z*i,
                  w*k + x*j - y*i + z*s, w*s - x*i - y*j - z*k];
    const length = Math.hypot(...next);
    orientation = next.map(value => value / length);
    draw();
  }

  function cameraBasis() {
    const [x, y, z, w] = orientation;
    // The shader traces in the model's coordinate system, so apply the inverse rotation.
    const basis = [
      1-2*(y*y+z*z), 2*(x*y-w*z), 2*(x*z+w*y),
      2*(x*y+w*z), 1-2*(x*x+z*z), 2*(y*z-w*x),
      2*(x*z-w*y), 2*(y*z+w*x), 1-2*(x*x+y*y)
    ];
    for (let column = 0; column < 9; column += 3) {
      for (let row = 0; row < 3; row++) {
        view[column + row] = home[row] * basis[column] + home[row + 3] * basis[column + 1]
                           + home[row + 6] * basis[column + 2];
      }
    }
    return view;
  }

  const vertex = `
    attribute vec2 aPosition;
    void main() { gl_Position = vec4(aPosition, 0., 1.); }
  `;
  const fragment = `
    precision highp float;
    uniform vec2 uSize;
    uniform mat3 uView;
    uniform mat3 uHome;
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

    vec3 studioVector(vec3 v) {
      return uHome * vec3(dot(v, uView[0]), dot(v, uView[1]), dot(v, uView[2]));
    }

    void main() {
      vec2 uv = (gl_FragCoord.xy - .5 * uSize) / uSize.y;
      vec3 target = vec3(0., 1.10, -.09);
      vec3 eye = target + 8.0 * uView[2];
      // Leave clearance for a mounting-foot corner when the part rolls onto its diagonal.
      vec3 ray = normalize(uView * vec3(uv * .515, -1.));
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
      vec3 reflected = studioVector(reflect(ray, n));
      vec3 studioPoint = target + studioVector(p - target);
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
    const basis = gl.getUniformLocation(program, "uView");
    gl.uniformMatrix3fv(gl.getUniformLocation(program, "uHome"), false, home);
    return () => {
      // Supersample the ray-traced silhouette at rest. Bound work while tracking a finger.
      const density = Math.min(2, Math.max(1.5, window.devicePixelRatio || 1));
      const scale = Math.min(pointer === null ? density : 1.25,
        (pointer === null ? 1280 : 720) / Math.max(1, canvas.clientWidth));
      const width = Math.max(1, Math.round(canvas.clientWidth * scale));
      const height = Math.max(1, Math.round(canvas.clientHeight * scale));
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width;
        canvas.height = height;
      }
      gl.viewport(0, 0, width, height);
      gl.uniform2f(size, width, height);
      gl.uniformMatrix3fv(basis, false, cameraBasis());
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

  const directions = {left: [0, -1], right: [0, 1], up: [-1, 0], down: [1, 0]};
  function turn(direction, degrees) {
    if (direction === "reset") {
      orientation = [0, 0, 0, 1];
      draw();
      return;
    }
    const [x, y] = directions[direction];
    const half = degrees * radians / 2;
    rotate(x * Math.sin(half), y * Math.sin(half), 0, Math.cos(half));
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

  function release() {
    if (pointer === null) return;
    const id = pointer;
    pointer = null;
    if (canvas.hasPointerCapture(id)) canvas.releasePointerCapture(id);
    canvas.classList.remove("is-turning");
    draw();
  }
  canvas.addEventListener("webglcontextlost", event => {
    event.preventDefault();
    render = null;
    release();
    enable(false);
  });
  canvas.addEventListener("webglcontextrestored", initialize);
  canvas.addEventListener("pointerdown", event => {
    if (pointer !== null || !event.isPrimary || event.button !== 0) return;
    pointer = event.pointerId;
    lastPoint = trackball(event.clientX, event.clientY, canvas.getBoundingClientRect());
    canvas.setPointerCapture(pointer);
    canvas.classList.add("is-turning");
  });
  canvas.addEventListener("pointermove", event => {
    if (event.pointerId !== pointer) return;
    const next = trackball(event.clientX, event.clientY, canvas.getBoundingClientRect());
    const [x, y, z] = lastPoint;
    const [i, j, k] = next;
    // The cross and dot products give the shortest rotation between the two contact points.
    rotate(y*k - z*j, z*i - x*k, x*j - y*i, 1 + x*i + y*j + z*k);
    lastPoint = next;
  });
  for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
    canvas.addEventListener(type, event => { if (event.pointerId === pointer) release(); });
  }
  controls.addEventListener("click", event => {
    const button = event.target.closest("button[data-turn]");
    if (button) turn(button.dataset.turn, 30);
  });
  const keys = {ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down", Home: "reset"};
  figure.addEventListener("keydown", event => {
    if (event.altKey || event.ctrlKey || event.metaKey || !Object.hasOwn(keys, event.key)) return;
    event.preventDefault();
    turn(keys[event.key], 15);
  });
  new ResizeObserver(draw).observe(figure);
  const visible = new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting) return;
    visible.disconnect();
    const intro = document.querySelector("#intro");
    if (intro?.open) intro.addEventListener("close", initialize, {once: true});
    else initialize();
  });
  visible.observe(figure);
})();
