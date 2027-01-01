/* A progressive enhancement. The host's CSS artwork remains visible without WebGL. */
(() => {
  "use strict";

  const vertexSource = `#version 300 es
    layout(location = 0) in vec2 position;
    void main() { gl_Position = vec4(position, 0.0, 1.0); }
  `;
  const fragmentSource = `#version 300 es
    precision highp float;
    uniform vec2 resolution;
    uniform vec2 pointer;
    uniform float clock;
    out vec4 color;

    float grain(vec2 p) {
      vec3 q = fract(vec3(p.xyx) * 0.1031);
      q += dot(q, q.yxz + 33.33);
      return fract((q.x + q.y) * q.z);
    }

    void main() {
      vec2 uv = gl_FragCoord.xy / resolution;
      vec2 p = (uv - 0.5) * vec2(resolution.x / resolution.y, 1.0);
      p += pointer * vec2(0.035, 0.025);
      float t = clock * 0.12;
      float bend = p.y + 0.22 * sin(p.x * 2.1 + t)
                        + 0.075 * sin(p.x * 4.6 - t * 0.7);
      float fold = bend + 0.24 * p.x;
      float ridge = exp(-abs(fold - 0.08) * 27.0);
      float shoulder = exp(-abs(fold - 0.08) * 5.5);
      float echo = exp(-abs(fold + 0.29) * 17.0);
      float rim = pow(clamp(1.0 - abs(sin(fold * 3.7 + 0.7)), 0.0, 1.0), 3.0);
      float light = smoothstep(-0.65, 0.7, p.x + 0.25 * p.y);
      vec3 ink = vec3(0.025, 0.060, 0.115);
      vec3 blue = vec3(0.075, 0.17, 0.26);
      vec3 steel = vec3(0.31, 0.43, 0.51);
      vec3 brass = vec3(0.73, 0.61, 0.39);
      vec3 c = mix(ink, blue, 0.22 + 0.66 * light);
      c = mix(c, steel, shoulder * (0.16 + 0.19 * light));
      c += steel * echo * 0.12;
      c = mix(c, brass, ridge * (0.20 + 0.27 * light));
      c += vec3(0.12, 0.17, 0.20) * rim * 0.15;
      c *= 1.0 - 0.16 * smoothstep(0.35, 1.15, length(uv - 0.5));
      c += (grain(gl_FragCoord.xy) - 0.5) / 120.0;
      color = vec4(c, 1.0);
    }
  `;

  class GlassAtmosphere extends HTMLElement {
    connectedCallback() {
      this.canvas = this.querySelector("canvas");
      if (!this.canvas) return;
      this.motion = matchMedia("(prefers-reduced-motion: reduce)");
      this.finePointer = matchMedia("(pointer: fine)");
      this.visible = !("IntersectionObserver" in window);
      this.pointer = [0, 0];
      this.target = [0, 0];
      this.elapsed = 0;
      this.frame = 0;
      this.last = 0;
      this.onFrame = this.draw.bind(this);
      this.onVisibility = () => this.sync();
      this.onMotion = () => this.configure();
      this.onMove = (event) => {
        if (!this.finePointer.matches) return;
        const r = this.getBoundingClientRect();
        if (!r.width || !r.height) return;
        this.target = [
          Math.max(-1, Math.min(1, (event.clientX - r.left) / r.width * 2 - 1)),
          Math.max(-1, Math.min(1, 1 - (event.clientY - r.top) / r.height * 2)),
        ];
      };
      this.onLost = (event) => {
        event.preventDefault();
        this.stop();
        this.classList.remove("is-ready");
        this.gpu = null;
      };
      this.onRestored = () => this.configure();
      document.addEventListener("visibilitychange", this.onVisibility);
      this.motion.addEventListener("change", this.onMotion);
      window.addEventListener("pointermove", this.onMove, { passive: true });
      this.canvas.addEventListener("webglcontextlost", this.onLost);
      this.canvas.addEventListener("webglcontextrestored", this.onRestored);
      if ("ResizeObserver" in window) {
        this.resizeObserver = new ResizeObserver(() => this.resize());
        this.resizeObserver.observe(this);
      } else {
        window.addEventListener("resize", this.onVisibility);
      }
      if ("IntersectionObserver" in window) {
        this.intersection = new IntersectionObserver(([entry]) => {
          this.visible = entry.isIntersecting;
          this.sync();
        });
        this.intersection.observe(this);
      }
      this.configure();
    }

    configure() {
      const constrained = this.motion.matches || navigator.connection?.saveData ||
        (navigator.hardwareConcurrency && navigator.hardwareConcurrency <= 2) ||
        (navigator.deviceMemory && navigator.deviceMemory <= 2);
      if (constrained) {
        this.stop();
        this.dispose();
        return;
      }
      if (!this.gpu) this.init();
      this.sync();
    }

    init() {
      let gl;
      const shaders = [];
      let program, buffer, vao;
      try {
        gl = this.canvas.getContext("webgl2", {
          alpha: false, antialias: false, depth: false, stencil: false,
          powerPreference: "low-power",
        });
        if (!gl) return;
        for (const [type, source] of [[gl.VERTEX_SHADER, vertexSource], [gl.FRAGMENT_SHADER, fragmentSource]]) {
          const shader = gl.createShader(type);
          if (!shader) throw new Error("Shader allocation failed");
          shaders.push(shader);
          gl.shaderSource(shader, source);
          gl.compileShader(shader);
          if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error("Shader compilation failed");
        }
        program = gl.createProgram();
        if (!program) throw new Error("Program allocation failed");
        shaders.forEach((shader) => gl.attachShader(program, shader));
        gl.linkProgram(program);
        if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error("Program link failed");
        buffer = gl.createBuffer();
        vao = gl.createVertexArray();
        if (!buffer || !vao) throw new Error("Geometry allocation failed");
        gl.bindVertexArray(vao);
        gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
        gl.enableVertexAttribArray(0);
        gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
        this.gpu = {
          gl, program, buffer, vao,
          resolution: gl.getUniformLocation(program, "resolution"),
          pointer: gl.getUniformLocation(program, "pointer"),
          clock: gl.getUniformLocation(program, "clock"),
        };
        this.resize();
      } catch {
        if (gl) {
          if (vao) gl.deleteVertexArray(vao);
          if (buffer) gl.deleteBuffer(buffer);
          if (program) gl.deleteProgram(program);
        }
      } finally {
        if (gl) shaders.forEach((shader) => gl.deleteShader(shader));
      }
    }

    resize() {
      if (!this.gpu) return;
      const { width, height } = this.getBoundingClientRect();
      if (!width || !height) return;
      const scale = Math.min(devicePixelRatio || 1, 1.5, Math.sqrt(1300000 / (width * height)));
      const w = Math.max(1, Math.round(width * scale));
      const h = Math.max(1, Math.round(height * scale));
      if (this.canvas.width !== w || this.canvas.height !== h) {
        this.canvas.width = w;
        this.canvas.height = h;
      }
      this.gpu.gl.viewport(0, 0, w, h);
    }

    sync() {
      if (!this.gpu || !this.visible || document.hidden) {
        this.stop();
      } else if (!this.frame) {
        this.resize();
        this.frame = requestAnimationFrame(this.onFrame);
      }
    }

    draw(now) {
      this.frame = 0;
      if (!this.gpu || !this.visible || document.hidden) return;
      if (!this.last || now - this.last >= 1000 / 30) {
        const dt = this.last ? Math.min((now - this.last) / 1000, 0.1) : 0;
        this.last = now;
        this.elapsed += dt;
        this.pointer = this.pointer.map((v, i) => v + (this.target[i] - v) * 0.08);
        const { gl, program, vao, resolution, pointer, clock } = this.gpu;
        gl.useProgram(program);
        gl.bindVertexArray(vao);
        gl.uniform2f(resolution, this.canvas.width, this.canvas.height);
        gl.uniform2f(pointer, ...this.pointer);
        gl.uniform1f(clock, this.elapsed);
        gl.drawArrays(gl.TRIANGLES, 0, 3);
        this.classList.add("is-ready");
      }
      this.frame = requestAnimationFrame(this.onFrame);
    }

    stop() {
      if (this.frame) cancelAnimationFrame(this.frame);
      this.frame = 0;
      this.last = 0;
    }

    dispose() {
      this.classList.remove("is-ready");
      if (!this.gpu) return;
      const { gl, program, buffer, vao } = this.gpu;
      gl.deleteVertexArray(vao);
      gl.deleteBuffer(buffer);
      gl.deleteProgram(program);
      this.gpu = null;
    }

    disconnectedCallback() {
      if (!this.canvas) return;
      this.stop();
      this.dispose();
      this.resizeObserver?.disconnect();
      this.intersection?.disconnect();
      document.removeEventListener("visibilitychange", this.onVisibility);
      this.motion.removeEventListener("change", this.onMotion);
      window.removeEventListener("pointermove", this.onMove);
      window.removeEventListener("resize", this.onVisibility);
      this.canvas.removeEventListener("webglcontextlost", this.onLost);
      this.canvas.removeEventListener("webglcontextrestored", this.onRestored);
    }
  }

  if ("customElements" in window && !customElements.get("glass-atmosphere")) {
    customElements.define("glass-atmosphere", GlassAtmosphere);
  }
})();
