// Studio renderer for the local, normalized iPhone GLB. The model uses one
// interleaved vertex/index buffer and one embedded dashboard screen texture.
const vertex = `#version 300 es
layout(location=0) in vec3 position;
layout(location=1) in vec3 normal;
layout(location=2) in vec2 uv;
uniform vec3 pose;
uniform vec2 frame;
out vec3 viewPosition, viewNormal, modelPosition;
out vec2 displayUV;
mat2 rotate(float a) {
  float c=cos(a), s=sin(a);
  return mat2(c,s,-s,c);
}
vec3 place(vec3 p) {
  p.zx=rotate(pose.y)*p.zx;
  p.yz=rotate(pose.x)*p.yz;
  p.xy=rotate(pose.z)*p.xy;
  return p;
}
void main() {
  modelPosition=position;
  viewPosition=place(position);
  viewNormal=place(normal);
  displayUV=uv;
  gl_Position=vec4(viewPosition.xy*frame, -viewPosition.z*.73, 1.-viewPosition.z/6.8);
}`;

const fragment = `#version 300 es
precision highp float;
in vec3 viewPosition,viewNormal,modelPosition;
in vec2 displayUV;
uniform int material;
uniform sampler2D display;
out vec4 pixel;

// Soft rectangular emitters reflected in the rail give it a continuous moving highlight.
float strip(vec3 r,vec3 axis,vec2 size) {
  vec3 d=normalize(axis), u=normalize(cross(vec3(0,1,0),d)), v=cross(d,u);
  float facing=dot(r,d);
  vec2 t=abs(vec2(dot(r,u),dot(r,v)))/max(facing,.001);
  vec2 intensity=1.-smoothstep(size*.52,size,t);
  return step(.001,facing)*intensity.x*intensity.y;
}
void main() {
  vec3 n=normalize(viewNormal), v=normalize(vec3(0,0,6.8)-viewPosition);
  vec3 r=reflect(-v,n);
  float lobe=pow(max(dot(r,normalize(vec3(-.55,.98,.88)-viewPosition*.21)),0.),6.);
  float key=strip(r,vec3(-.73,.25,.9),vec2(.42,1.65));
  float edge=strip(r,vec3(.85,.24,.78),vec2(.2,1.6));
  float environment=.13+.12*max(0.,r.y)+.2*max(0.,-r.y)+.62*key+.82*edge+.47*lobe;
  float diffuse=.49+.32*max(0.,dot(n,normalize(vec3(-.58,.82,1.))))+.17*max(0.,dot(n,normalize(vec3(.8,.1,-.7))));
  float fresnel=pow(1.-clamp(dot(n,v),0.,1.),3.);
  vec3 c;
  if(material==5) { // Self-lit dashboard, sampled in the UVs authored into the model.
    c=texture(display,displayUV).rgb*.99+(.009*key+.007*fresnel);
  } else if(material==4) { // Rear protective glass; the front display has its own gloss.
    if(modelPosition.z>0.) discard;
    pixel=vec4(vec3(.52,.59,.66),.025+.13*lobe+.1*fresnel); return;
  } else if(material==11) { // Lens glass and its cool coating
    c=vec3(.036,.049,.075)+vec3(.115,.17,.27)*lobe+vec3(.2,.22,.28)*key+environment*.07;
  } else if(material==0||material==3||material==7||material==9) {
    c=vec3(.060,.065,.07)*diffuse+(.028+.09*fresnel)*environment;
  } else if(material==8) {
    c=vec3(.91,.87,.73)*diffuse+environment*.07;
  } else if(material==1||material==6||material==10) { // Anodized rear shell and camera plateau
    vec3 base=material==6?vec3(.79,.8,.81):material==10?vec3(.65,.67,.69):vec3(.74,.75,.76);
    // A nearby strip and black flag vary across the flat back, unlike a distant light.
    vec3 softDirection=normalize(vec3(-1.0,.82,1.8)-viewPosition*.8);
    float softReflection=pow(max(dot(r,softDirection),0.),material==6 ? 4. : 9.);
    float fill=strip(r,normalize(vec3(.8,.22,1.22)-.48*viewPosition),vec2(.34,1.4));
    float sweep=smoothstep(-.75,.96,.62*viewPosition.y-.52*viewPosition.x);
    c=base*(diffuse-.085+.12*sweep)+.14*environment+vec3(.22,.24,.26)*softReflection
      +vec3(.13,.14,.15)*fill+.055*fresnel;
  } else if(material==12) {
    c=vec3(.32,.33,.34)*diffuse+environment*.22;
  } else { // Polished rail
    c=vec3(.34,.35,.36)*diffuse+vec3(.57,.58,.59)*environment+.11*fresnel;
  }
  pixel=vec4(clamp(c,0.,1.),1.);
}`;

function linkProgram(gl) {
  const program = gl.createProgram();
  for (const [type, source] of [
    [gl.VERTEX_SHADER, vertex],
    [gl.FRAGMENT_SHADER, fragment]
  ]) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
    gl.deleteShader(shader);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error("Phone shaders unavailable");
  return program;
}

export async function createPhone(canvas, modelURL, signal) {
  const gl = canvas.getContext("webgl2", {
    alpha: true,
    antialias: true,
    premultipliedAlpha: true,
    powerPreference: "low-power"
  });
  if (!gl) throw new Error("WebGL 2 unavailable");
  let disposed = false;
  function release() {
    if (disposed) return;
    disposed = true;
    gl.getExtension("WEBGL_lose_context")?.loseContext();
  }
  signal.addEventListener("abort", release, { once: true });
  try {
    signal.throwIfAborted();
    const response = await fetch(modelURL, { signal });
    if (!response.ok) throw new Error("Phone model unavailable");
    const file = await response.arrayBuffer();
    const header = new DataView(file);
    if (header.getUint32(0, true) !== 0x46546c67 || header.getUint32(4, true) !== 2)
      throw new Error("Unexpected phone asset");
    const jsonLength = header.getUint32(12, true);
    const model = JSON.parse(new TextDecoder().decode(new Uint8Array(file, 20, jsonLength)));
    const data = new Uint8Array(file, 28 + jsonLength);
    const screenImage = model.images[0];
    const view = model.bufferViews[screenImage.bufferView];
    const picture = new Blob([data.subarray(view.byteOffset, view.byteOffset + view.byteLength)], {
      type: screenImage.mimeType
    });
    const image = await createImageBitmap(picture, { imageOrientation: "none" });
    try {
      signal.throwIfAborted();
      if (gl.isContextLost()) throw new Error("Phone context unavailable");
      const program = linkProgram(gl);
      gl.useProgram(program);
      const displayTexture = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, displayTexture);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
      gl.generateMipmap(gl.TEXTURE_2D);
      const buffers = new Map();
      function bindAccessor(accessor, target) {
        const bufferView = model.bufferViews[accessor.bufferView];
        if (!buffers.has(accessor.bufferView)) {
          const buffer = gl.createBuffer();
          gl.bindBuffer(target, buffer);
          gl.bufferData(
            target,
            data.subarray(bufferView.byteOffset, bufferView.byteOffset + bufferView.byteLength),
            gl.STATIC_DRAW
          );
          buffers.set(accessor.bufferView, buffer);
        } else gl.bindBuffer(target, buffers.get(accessor.bufferView));
        return bufferView;
      }
      const drawCalls = model.meshes
        .flatMap((mesh) => mesh.primitives)
        .map((primitive) => {
          const vao = gl.createVertexArray();
          gl.bindVertexArray(vao);
          for (const [location, semantic, width] of [
            [0, "POSITION", 3],
            [1, "NORMAL", 3],
            [2, "TEXCOORD_0", 2]
          ]) {
            const accessor = model.accessors[primitive.attributes[semantic]];
            const bufferView = bindAccessor(accessor, gl.ARRAY_BUFFER);
            gl.enableVertexAttribArray(location);
            gl.vertexAttribPointer(
              location,
              width,
              accessor.componentType,
              false,
              bufferView.byteStride || 0,
              accessor.byteOffset || 0
            );
          }
          const indices = model.accessors[primitive.indices];
          bindAccessor(indices, gl.ELEMENT_ARRAY_BUFFER);
          return { vao, material: primitive.material, indices };
        });
      // Transparent cover is drawn over the opaque shell.
      drawCalls.sort((a, b) => Number(a.material === 4) - Number(b.material === 4));
      const pose = gl.getUniformLocation(program, "pose"),
        frame = gl.getUniformLocation(program, "frame");
      const material = gl.getUniformLocation(program, "material");
      const maxSize = gl.getParameter(gl.MAX_RENDERBUFFER_SIZE);
      gl.clearColor(0, 0, 0, 0);
      gl.enable(gl.DEPTH_TEST);
      gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      return function draw(progress) {
        if (disposed || gl.isContextLost()) return false;
        // Only the handset surface needs a depth buffer. CSS draws the 4K studio and type.
        const cssWidth = canvas.clientWidth,
          cssHeight = canvas.clientHeight;
        if (!cssWidth || !cssHeight) return false;
        const dpr = Math.min(
          window.devicePixelRatio || 1,
          3,
          maxSize / cssWidth,
          maxSize / cssHeight,
          Math.sqrt(3200000 / (cssWidth * cssHeight))
        );
        const width = Math.round(cssWidth * dpr),
          height = Math.round(cssHeight * dpr);
        if (canvas.width !== width || canvas.height !== height) {
          canvas.width = width;
          canvas.height = height;
        }
        gl.viewport(0, 0, width, height);
        gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
        const yScale = Math.min(0.91, (0.95 * width) / height / 0.56);
        gl.uniform2f(frame, (yScale * height) / width, yScale);
        const smooth = progress * progress * (3 - 2 * progress);
        const travel = Math.sin(Math.PI * smooth);
        gl.uniform3f(pose, -0.03 + 0.105 * travel, -0.285 + smooth * 2 * Math.PI, -0.07 + 0.035 * travel);
        for (const part of drawCalls) {
          if (part.material === 4) {
            gl.enable(gl.BLEND);
            gl.depthMask(false);
          }
          gl.uniform1i(material, part.material);
          gl.bindVertexArray(part.vao);
          gl.drawElements(
            gl.TRIANGLES,
            part.indices.count,
            part.indices.componentType,
            part.indices.byteOffset || 0
          );
        }
        gl.disable(gl.BLEND);
        gl.depthMask(true);
        return true;
      };
    } finally {
      image.close();
    }
  } catch (error) {
    release();
    throw error;
  }
}
