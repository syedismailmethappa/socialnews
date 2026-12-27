import { useEffect, useRef } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { BROADCAST_ARCS, CONTINENT_POLYGONS, GLOBAL_NEWS_HUBS } from './worldLandData';

interface IsmaNewsGlobe3DProps {
  onUnavailable?: () => void;
  className?: string;
}

const EARTH_RADIUS = 2.0;

// Pre-allocated scratch helpers for zero per-frame GC
const _vecA = new THREE.Vector3();
const _vecB = new THREE.Vector3();
const _vecC = new THREE.Vector3();
const _tangent = new THREE.Vector3();
const _normal = new THREE.Vector3();
const _binormal = new THREE.Vector3();
const _zAxis = new THREE.Vector3(0, 0, 1);

function detectSoftwareWebGL(): boolean {
  try {
    const probe = document.createElement('canvas');
    const gl = probe.getContext('webgl2') || probe.getContext('webgl');
    if (!gl) return true;
    const ext = gl.getExtension('WEBGL_debug_renderer_info');
    const param = ext ? ext.UNMASKED_RENDERER_WEBGL : gl.RENDERER;
    const rendererStr = String(gl.getParameter(param) || '');
    gl.getExtension('WEBGL_lose_context')?.loseContext();
    return /SwiftShader|llvmpipe|softpipe|Software|Basic Render/i.test(rendererStr);
  } catch {
    return true;
  }
}

function latLonToVec3(lat: number, lon: number, radius: number, target = new THREE.Vector3()): THREE.Vector3 {
  const phi = THREE.MathUtils.degToRad(90 - lat);
  const theta = THREE.MathUtils.degToRad(lon + 180);
  target.set(
    -radius * Math.sin(phi) * Math.cos(theta),
    radius * Math.cos(phi),
    radius * Math.sin(phi) * Math.sin(theta)
  );
  return target;
}

function vec3ToLatLon(v: THREE.Vector3): { lat: number; lon: number } {
  const r = v.length() || 1;
  const lat = 90 - THREE.MathUtils.radToDeg(Math.acos(THREE.MathUtils.clamp(v.y / r, -1, 1)));
  // Inverse of x = -r*sin(phi)*cos(theta), z = r*sin(phi)*sin(theta)
  const theta = THREE.MathUtils.radToDeg(Math.atan2(v.z, -v.x));
  let lon = theta - 180;
  if (lon < -180) lon += 360;
  if (lon > 180) lon -= 360;
  return { lat, lon };
}

function drawWorldPolygons(ctx: CanvasRenderingContext2D, width: number, height: number) {
  for (const poly of CONTINENT_POLYGONS) {
    if (poly.length < 3) continue;
    ctx.beginPath();
    poly.forEach(([lon, lat], i) => {
      const x = ((lon + 180) / 360) * width;
      const y = ((90 - lat) / 180) * height;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
  }
}

function buildEarthTextures(maxAnisotropy: number) {
  const width = 2048;
  const height = 1024;

  // 1) Binary land mask canvas (used for albedo, bump, roughness, and dot-sampling)
  const maskCanvas = document.createElement('canvas');
  maskCanvas.width = width;
  maskCanvas.height = height;
  const mctx = maskCanvas.getContext('2d')!;
  mctx.fillStyle = '#000000';
  mctx.fillRect(0, 0, width, height);
  mctx.fillStyle = '#ffffff';
  mctx.strokeStyle = '#ffffff';
  mctx.lineWidth = 2;
  drawWorldPolygons(mctx, width, height);
  const maskData = mctx.getImageData(0, 0, width, height).data;

  // 2) Albedo / Color map (deep broadcast oceans + darker royal-blue landmasses + crisp coastlines + graticule)
  const colorCanvas = document.createElement('canvas');
  colorCanvas.width = width;
  colorCanvas.height = height;
  const cctx = colorCanvas.getContext('2d')!;

  const oceanGrad = cctx.createLinearGradient(0, 0, 0, height);
  oceanGrad.addColorStop(0, '#072459');
  oceanGrad.addColorStop(0.22, '#041438');
  oceanGrad.addColorStop(0.5, '#030d28');
  oceanGrad.addColorStop(0.78, '#041438');
  oceanGrad.addColorStop(1, '#072459');
  cctx.fillStyle = oceanGrad;
  cctx.fillRect(0, 0, width, height);

  // Subtle lat/lon broadcast graticule grid
  cctx.strokeStyle = 'rgba(56, 189, 248, 0.14)';
  cctx.lineWidth = 1.25;
  for (let lon = -180; lon <= 180; lon += 15) {
    const x = ((lon + 180) / 360) * width;
    cctx.beginPath();
    cctx.moveTo(x, 0);
    cctx.lineTo(x, height);
    cctx.stroke();
  }
  for (let lat = -75; lat <= 75; lat += 15) {
    const y = ((90 - lat) / 180) * height;
    cctx.beginPath();
    cctx.moveTo(0, y);
    cctx.lineTo(width, y);
    cctx.stroke();
  }
  // Slightly brighter equator line
  cctx.strokeStyle = 'rgba(96, 165, 250, 0.25)';
  cctx.lineWidth = 2;
  cctx.beginPath();
  cctx.moveTo(0, height / 2);
  cctx.lineTo(width, height / 2);
  cctx.stroke();

  // Filled continents with glowing coastal rims
  cctx.fillStyle = '#092b66';
  cctx.strokeStyle = 'rgba(56, 189, 248, 0.65)';
  cctx.lineWidth = 2.6;
  drawWorldPolygons(cctx, width, height);

  // 3) Emissive map (illuminated coastlines + subtle city lights clusters)
  const emissiveCanvas = document.createElement('canvas');
  emissiveCanvas.width = width;
  emissiveCanvas.height = height;
  const ectx = emissiveCanvas.getContext('2d')!;
  ectx.fillStyle = '#000000';
  ectx.fillRect(0, 0, width, height);
  ectx.fillStyle = '#031538';
  ectx.strokeStyle = '#0ea5e9';
  ectx.lineWidth = 3.2;
  drawWorldPolygons(ectx, width, height);

  // Soft city light accents around major populated hubs
  for (const hub of GLOBAL_NEWS_HUBS) {
    const hx = ((hub.lon + 180) / 360) * width;
    const hy = ((90 - hub.lat) / 180) * height;
    const g = ectx.createRadialGradient(hx, hy, 2, hx, hy, hub.isPrimary ? 55 : 36);
    g.addColorStop(0, hub.isPrimary ? 'rgba(251, 113, 133, 0.95)' : 'rgba(125, 211, 252, 0.85)');
    g.addColorStop(0.45, hub.isPrimary ? 'rgba(220, 38, 38, 0.35)' : 'rgba(14, 165, 233, 0.25)');
    g.addColorStop(1, 'rgba(0, 0, 0, 0)');
    ectx.fillStyle = g;
    ectx.beginPath();
    ectx.arc(hx, hy, hub.isPrimary ? 55 : 36, 0, Math.PI * 2);
    ectx.fill();
  }

  // 4) Roughness map (glossy oceans = dark/low roughness, matte land = lighter/higher roughness)
  const roughCanvas = document.createElement('canvas');
  roughCanvas.width = width;
  roughCanvas.height = height;
  const rctx = roughCanvas.getContext('2d')!;
  rctx.fillStyle = '#404040'; // ~0.25 ocean roughness for specular glint
  rctx.fillRect(0, 0, width, height);
  rctx.fillStyle = '#c8c8c8'; // ~0.78 land roughness
  rctx.strokeStyle = '#c8c8c8';
  rctx.lineWidth = 1;
  drawWorldPolygons(rctx, width, height);

  // 5) Procedural wispy cloud texture
  const cloudCanvas = document.createElement('canvas');
  cloudCanvas.width = 1024;
  cloudCanvas.height = 512;
  const clctx = cloudCanvas.getContext('2d')!;
  clctx.clearRect(0, 0, 1024, 512);
  let seed = 4219;
  const rand = () => {
    seed = (seed * 16807) % 2147483647;
    return (seed - 1) / 2147483646;
  };
  for (let i = 0; i < 240; i++) {
    const cx = rand() * 1024;
    const cy = 40 + rand() * 432;
    const rx = 28 + rand() * 90;
    const ry = 8 + rand() * 24;
    const grad = clctx.createRadialGradient(cx, cy, 0, cx, cy, rx);
    grad.addColorStop(0, `rgba(191, 219, 254, ${0.06 + rand() * 0.1})`);
    grad.addColorStop(1, 'rgba(191, 219, 254, 0)');
    clctx.save();
    clctx.translate(cx, cy);
    clctx.scale(1, ry / rx);
    clctx.fillStyle = grad;
    clctx.beginPath();
    clctx.arc(0, 0, rx, 0, Math.PI * 2);
    clctx.fill();
    clctx.restore();
  }

  const colorMap = new THREE.CanvasTexture(colorCanvas);
  colorMap.colorSpace = THREE.SRGBColorSpace;
  colorMap.anisotropy = maxAnisotropy;

  const emissiveMap = new THREE.CanvasTexture(emissiveCanvas);
  emissiveMap.colorSpace = THREE.SRGBColorSpace;
  emissiveMap.anisotropy = maxAnisotropy;

  const bumpMap = new THREE.CanvasTexture(maskCanvas);
  bumpMap.colorSpace = THREE.NoColorSpace;
  bumpMap.anisotropy = maxAnisotropy;

  const roughnessMap = new THREE.CanvasTexture(roughCanvas);
  roughnessMap.colorSpace = THREE.NoColorSpace;
  roughnessMap.anisotropy = maxAnisotropy;

  const cloudMap = new THREE.CanvasTexture(cloudCanvas);
  cloudMap.colorSpace = THREE.SRGBColorSpace;
  cloudMap.anisotropy = maxAnisotropy;

  const isLand = (lat: number, lon: number): boolean => {
    const px = Math.min(width - 1, Math.max(0, Math.floor(((lon + 180) / 360) * width)));
    const py = Math.min(height - 1, Math.max(0, Math.floor(((90 - lat) / 180) * height)));
    return maskData[(py * width + px) * 4] > 128;
  };

  return { colorMap, emissiveMap, bumpMap, roughnessMap, cloudMap, isLand };
}

/**
 * Builds a tapered curved 3D ribbon mesh along a circular arc to recreate the
 * swept red and white broadcast swooshes from the IsmaNEWS logo in true 3D.
 */
function buildTaperedArcRibbon(
  radius: number,
  startAngle: number,
  endAngle: number,
  maxWidth: number,
  maxThickness: number,
  segments = 96
): THREE.BufferGeometry {
  const ringSegs = 12;
  const positions: number[] = [];
  const uvs: number[] = [];
  const indices: number[] = [];

  for (let i = 0; i <= segments; i++) {
    const t = i / segments;
    const angle = THREE.MathUtils.lerp(startAngle, endAngle, t);
    // Smooth tapered profile: pointed ends, bold sweeping belly
    const taper = Math.pow(Math.sin(t * Math.PI), 0.72);
    const halfW = Math.max(0.004, maxWidth * 0.5 * taper);
    const halfT = Math.max(0.003, maxThickness * 0.5 * taper);

    const cx = Math.cos(angle) * radius;
    const cy = Math.sin(angle) * radius;
    _vecA.set(cx, cy, 0);
    _tangent.set(-Math.sin(angle), Math.cos(angle), 0).normalize();
    _normal.set(Math.cos(angle), Math.sin(angle), 0).normalize();
    _binormal.set(0, 0, 1);

    for (let j = 0; j <= ringSegs; j++) {
      const a = (j / ringSegs) * Math.PI * 2;
      const ca = Math.cos(a);
      const sa = Math.sin(a);
      _vecB
        .copy(_vecA)
        .addScaledVector(_normal, ca * halfW)
        .addScaledVector(_binormal, sa * halfT);
      positions.push(_vecB.x, _vecB.y, _vecB.z);
      uvs.push(t, j / ringSegs);
    }
  }

  const row = ringSegs + 1;
  for (let i = 0; i < segments; i++) {
    for (let j = 0; j < ringSegs; j++) {
      const a = i * row + j;
      const b = a + row;
      const c = b + 1;
      const d = a + 1;
      indices.push(a, b, d, b, c, d);
    }
  }

  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  geometry.setIndex(indices);
  geometry.computeVertexNormals();
  return geometry;
}

export function IsmaNewsGlobe3D({ onUnavailable, className = '' }: IsmaNewsGlobe3DProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const onUnavailableRef = useRef(onUnavailable);
  onUnavailableRef.current = onUnavailable;

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const isSoftwareGl = detectSoftwareWebGL();
    const prefersReducedMotion =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({
        antialias: !isSoftwareGl,
        alpha: false,
        powerPreference: 'high-performance',
      });
    } catch {
      onUnavailableRef.current?.();
      return;
    }

    const width = container.clientWidth || window.innerWidth;
    const height = container.clientHeight || window.innerHeight;
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.15;
    renderer.setPixelRatio(isSoftwareGl ? 1 : Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(width, height);
    renderer.setClearColor(0x01021f, 1);
    renderer.shadowMap.enabled = false;

    const canvas = renderer.domElement;
    canvas.style.display = 'block';
    canvas.style.width = '100%';
    canvas.style.height = '100%';
    canvas.style.touchAction = 'pan-y';
    container.appendChild(canvas);

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x01021f);
    scene.fog = new THREE.FogExp2(0x01021f, 0.022);

    const camera = new THREE.PerspectiveCamera(38, width / height, 0.1, 100);
    // Slightly pull back on narrow portrait viewports so the full 3D globe + orbital rings fit cleanly
    const initialDistance = width < 640 ? 8.3 : width < 1024 ? 7.3 : 6.75;
    camera.position.set(0, 0.08, initialDistance);

    // Zero-dependency studio PBR environment map
    const pmremGenerator = new THREE.PMREMGenerator(renderer);
    const roomEnv = new RoomEnvironment();
    const envTarget = pmremGenerator.fromScene(roomEnv, 0.04);
    scene.environment = envTarget.texture;
    roomEnv.dispose();
    pmremGenerator.dispose();

    // Three-point studio + orbital lighting rig
    const hemiLight = new THREE.HemisphereLight(0x60a5fa, 0x0b1536, 0.9);
    scene.add(hemiLight);

    const keyLight = new THREE.DirectionalLight(0xfff1dc, 2.3);
    keyLight.position.set(5.5, 4.5, 6.0);
    scene.add(keyLight);

    const rimLight = new THREE.DirectionalLight(0x0ea5e9, 2.4);
    rimLight.position.set(-5.0, 2.5, -4.5);
    scene.add(rimLight);

    const crimsonAccent = new THREE.PointLight(0xef4444, 6.5, 10, 2);
    crimsonAccent.position.set(0.0, -2.55, 1.45);
    scene.add(crimsonAccent);

    // Interactive orbit controls
    const controls = new OrbitControls(camera, canvas);
    controls.target.set(0, -0.32, 0);
    controls.enablePan = false;
    controls.enableZoom = false;
    controls.enableDamping = !isSoftwareGl;
    controls.dampingFactor = 0.06;
    controls.rotateSpeed = 0.6;
    controls.minPolarAngle = Math.PI * 0.22;
    controls.maxPolarAngle = Math.PI * 0.78;
    controls.autoRotate = false; // Earth spins cleanly independently of orbital swooshes

    // Disposable resource tracking
    const disposables: Array<{ dispose: () => void }> = [envTarget];
    const track = <T extends { dispose: () => void }>(item: T): T => {
      disposables.push(item);
      return item;
    };

    const maxAnisotropy = renderer.capabilities.getMaxAnisotropy();
    const earthTex = buildEarthTextures(maxAnisotropy);
    track(earthTex.colorMap);
    track(earthTex.emissiveMap);
    track(earthTex.bumpMap);
    track(earthTex.roughnessMap);
    track(earthTex.cloudMap);

    // Root globe group (tilted slightly to match real Earth axial tilt)
    const worldTiltGroup = new THREE.Group();
    worldTiltGroup.rotation.z = THREE.MathUtils.degToRad(14);
    worldTiltGroup.rotation.x = THREE.MathUtils.degToRad(10);
    scene.add(worldTiltGroup);

    // Spinning Earth sub-group
    const earthSpinGroup = new THREE.Group();
    // Orient India / Eurasia / Europe / Africa toward the viewer on first frame
    latLonToVec3(16, 74, 1, _vecC);
    earthSpinGroup.rotation.y = -Math.atan2(_vecC.x, _vecC.z);
    worldTiltGroup.add(earthSpinGroup);

    // 1. Solid Earth Sphere
    const earthGeo = track(new THREE.SphereGeometry(EARTH_RADIUS, 96, 64));
    const earthMat = track(
      new THREE.MeshPhysicalMaterial({
        map: earthTex.colorMap,
        emissiveMap: earthTex.emissiveMap,
        emissive: new THREE.Color(0x0ea5e9),
        emissiveIntensity: 0.75,
        bumpMap: earthTex.bumpMap,
        bumpScale: 0.032,
        roughnessMap: earthTex.roughnessMap,
        roughness: 1.0,
        metalness: 0.16,
        clearcoat: 0.55,
        clearcoatRoughness: 0.35,
      })
    );
    const earthMesh = new THREE.Mesh(earthGeo, earthMat);
    earthSpinGroup.add(earthMesh);

    // 2. Real-world Fibonacci Dotted Continents Layer (1 draw call, razor sharp)
    const dotSamples = 14000;
    const dotPositions: number[] = [];
    const dotColors: number[] = [];
    const dotSeeds: number[] = [];
    const goldenAngle = Math.PI * (3 - Math.sqrt(5));
    const colBright = new THREE.Color(0x38bdf8);
    const colDeep = new THREE.Color(0x0066ff);
    const colPrimary = new THREE.Color(0xf87171);

    for (let i = 0; i < dotSamples; i++) {
      const y = 1 - (i / (dotSamples - 1)) * 2;
      const rSlice = Math.sqrt(Math.max(0, 1 - y * y));
      const angle = goldenAngle * i;
      _vecA.set(Math.cos(angle) * rSlice, y, Math.sin(angle) * rSlice);
      const { lat, lon } = vec3ToLatLon(_vecA);
      if (!earthTex.isLand(lat, lon)) continue;

      const rr = EARTH_RADIUS + 0.012;
      dotPositions.push(_vecA.x * rr, _vecA.y * rr, _vecA.z * rr);

      // Subtle highlight around South Asia / Tamil Nadu hub
      const dIndia = Math.hypot(lat - 13.08, lon - 80.27);
      const mixAmt = Math.sin(lat * 0.07 + lon * 0.04) * 0.5 + 0.5;
      const c = _vecB.set(0, 0, 0);
      const finalColor = new THREE.Color().copy(colDeep).lerp(colBright, 0.3 + mixAmt * 0.65);
      if (dIndia < 9.5) {
        finalColor.lerp(colPrimary, Math.pow(1 - dIndia / 9.5, 1.8) * 0.85);
      }
      void c;
      dotColors.push(finalColor.r, finalColor.g, finalColor.b);
      dotSeeds.push((i * 1.61803) % (Math.PI * 2));
    }

    const dotGeo = track(new THREE.BufferGeometry());
    dotGeo.setAttribute('position', new THREE.Float32BufferAttribute(dotPositions, 3));
    dotGeo.setAttribute('color', new THREE.Float32BufferAttribute(dotColors, 3));
    dotGeo.setAttribute('aSeed', new THREE.Float32BufferAttribute(dotSeeds, 1));

    const dotMat = track(
      new THREE.ShaderMaterial({
        uniforms: {
          uTime: { value: 0 },
          uPixelRatio: { value: renderer.getPixelRatio() },
        },
        vertexShader: `
          attribute vec3 color;
          attribute float aSeed;
          uniform float uTime;
          uniform float uPixelRatio;
          varying vec3 vColor;
          varying float vAlpha;

          void main() {
            vColor = color;
            vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
            vec3 viewNormal = normalize(normalMatrix * normalize(position));
            vec3 viewDir = normalize(-mvPosition.xyz);
            float facing = dot(viewNormal, viewDir);
            float pulse = 0.82 + 0.18 * sin(uTime * 1.8 + aSeed);
            vAlpha = smoothstep(-0.15, 0.28, facing) * pulse;
            gl_PointSize = clamp((19.0 * uPixelRatio) / -mvPosition.z, 1.4, 5.2);
            gl_Position = projectionMatrix * mvPosition;
          }
        `,
        fragmentShader: `
          varying vec3 vColor;
          varying float vAlpha;

          void main() {
            float d = length(gl_PointCoord - vec2(0.5));
            if (d > 0.5) discard;
            float core = smoothstep(0.5, 0.12, d);
            float hot = smoothstep(0.24, 0.0, d);
            vec3 col = mix(vColor, vec3(0.92, 0.98, 1.0), hot * 0.55);
            gl_FragColor = vec4(col, core * vAlpha * 0.96);
          }
        `,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
      })
    );
    const continentDots = new THREE.Points(dotGeo, dotMat);
    earthSpinGroup.add(continentDots);

    // 3. Soft drifting cloud shell
    const cloudGeo = track(new THREE.SphereGeometry(EARTH_RADIUS + 0.048, 64, 48));
    const cloudMat = track(
      new THREE.MeshStandardMaterial({
        map: earthTex.cloudMap,
        transparent: true,
        opacity: 0.42,
        depthWrite: false,
        roughness: 1.0,
        metalness: 0.0,
      })
    );
    const cloudMesh = new THREE.Mesh(cloudGeo, cloudMat);
    earthSpinGroup.add(cloudMesh);

    // 4. Inner Fresnel atmospheric glow rim
    const atmoInnerGeo = track(new THREE.SphereGeometry(EARTH_RADIUS + 0.025, 64, 48));
    const atmoInnerMat = track(
      new THREE.ShaderMaterial({
        vertexShader: `
          varying vec3 vNormal;
          varying vec3 vViewPos;
          void main() {
            vNormal = normalize(normalMatrix * normal);
            vec4 mv = modelViewMatrix * vec4(position, 1.0);
            vViewPos = -mv.xyz;
            gl_Position = projectionMatrix * mv;
          }
        `,
        fragmentShader: `
          varying vec3 vNormal;
          varying vec3 vViewPos;
          void main() {
            float rim = 1.0 - max(0.0, dot(normalize(vNormal), normalize(vViewPos)));
            float intensity = pow(rim, 3.0) * 1.15;
            gl_FragColor = vec4(vec3(0.06, 0.56, 1.0) * intensity, intensity);
          }
        `,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
      })
    );
    const atmoInner = new THREE.Mesh(atmoInnerGeo, atmoInnerMat);
    scene.add(atmoInner);

    // 5. Outer BackSide atmospheric halo
    const atmoOuterGeo = track(new THREE.SphereGeometry(EARTH_RADIUS + 0.34, 64, 48));
    const atmoOuterMat = track(
      new THREE.ShaderMaterial({
        side: THREE.BackSide,
        vertexShader: `
          varying vec3 vNormal;
          varying vec3 vViewPos;
          void main() {
            vNormal = normalize(normalMatrix * normal);
            vec4 mv = modelViewMatrix * vec4(position, 1.0);
            vViewPos = -mv.xyz;
            gl_Position = projectionMatrix * mv;
          }
        `,
        fragmentShader: `
          varying vec3 vNormal;
          varying vec3 vViewPos;
          void main() {
            float intensity = pow(max(0.0, 0.64 - dot(normalize(vNormal), normalize(vViewPos))), 2.6);
            vec3 glow = mix(vec3(0.0, 0.32, 0.95), vec3(0.18, 0.72, 1.0), intensity);
            gl_FragColor = vec4(glow * intensity * 1.25, intensity);
          }
        `,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
      })
    );
    const atmoOuter = new THREE.Mesh(atmoOuterGeo, atmoOuterMat);
    scene.add(atmoOuter);

    // 6. Global News Hub Beacons & Animated Broadcast Arcs
    const hubPinGeo = track(new THREE.SphereGeometry(0.032, 16, 16));
    const hubRingGeo = track(new THREE.RingGeometry(0.052, 0.072, 24));
    const primaryHubMat = track(
      new THREE.MeshBasicMaterial({ color: 0xff3b3b })
    );
    const secondaryHubMat = track(
      new THREE.MeshBasicMaterial({ color: 0x7dd3fc })
    );
    const hubVectors: THREE.Vector3[] = [];
    for (const hub of GLOBAL_NEWS_HUBS) {
      const pos = latLonToVec3(hub.lat, hub.lon, EARTH_RADIUS + 0.022);
      hubVectors.push(pos);
      const pin = new THREE.Mesh(hubPinGeo, hub.isPrimary ? primaryHubMat : secondaryHubMat);
      pin.position.copy(pos);
      earthSpinGroup.add(pin);

      const ringMat = track(
        new THREE.MeshBasicMaterial({
          color: hub.isPrimary ? 0xff4545 : 0x38bdf8,
          side: THREE.DoubleSide,
          transparent: true,
          opacity: hub.isPrimary ? 0.85 : 0.55,
          depthWrite: false,
        })
      );
      const ring = new THREE.Mesh(hubRingGeo, ringMat);
      ring.position.copy(pos).multiplyScalar(1.003);
      ring.quaternion.setFromUnitVectors(_zAxis, pos.clone().normalize());
      earthSpinGroup.add(ring);
    }

    const arcUniformsList: Array<{ uTime: { value: number } }> = [];
    BROADCAST_ARCS.forEach(([fromIdx, toIdx], idx) => {
      const start = hubVectors[fromIdx];
      const end = hubVectors[toIdx];
      const dist = start.distanceTo(end);
      const mid = start
        .clone()
        .add(end)
        .multiplyScalar(0.5)
        .normalize()
        .multiplyScalar(EARTH_RADIUS + 0.24 + dist * 0.19);
      const curve = new THREE.QuadraticBezierCurve3(start, mid, end);
      const arcGeo = track(new THREE.TubeGeometry(curve, 48, 0.009, 6, false));
      const arcMat = track(
        new THREE.ShaderMaterial({
          uniforms: {
            uTime: { value: idx * 0.85 },
            uColorA: { value: new THREE.Color(idx < 4 ? 0xef4444 : 0x0ea5e9) },
            uColorB: { value: new THREE.Color(0xbae6fd) },
          },
          vertexShader: `
            varying vec2 vUv;
            void main() {
              vUv = uv;
              gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
            }
          `,
          fragmentShader: `
            uniform float uTime;
            uniform vec3 uColorA;
            uniform vec3 uColorB;
            varying vec2 vUv;
            void main() {
              float t = fract(vUv.x - uTime * 0.28);
              float pulse = smoothstep(0.0, 0.18, t) * smoothstep(0.45, 0.18, t);
              float base = 0.22;
              float alpha = clamp(base + pulse * 0.9, 0.0, 1.0);
              vec3 col = mix(uColorA, uColorB, pulse * 0.8);
              gl_FragColor = vec4(col, alpha);
            }
          `,
          transparent: true,
          depthWrite: false,
          blending: THREE.AdditiveBlending,
        })
      );
      arcUniformsList.push(arcMat.uniforms as { uTime: { value: number } });
      earthSpinGroup.add(new THREE.Mesh(arcGeo, arcMat));
    });

    // 7. Signature 3D Swept Orbital Broadcast Swoosh Rings (White + Crimson + Pulse Node)
    const swooshesGroup = new THREE.Group();
    scene.add(swooshesGroup);

    const whiteArcGeo = track(
      buildTaperedArcRibbon(2.38, THREE.MathUtils.degToRad(160), THREE.MathUtils.degToRad(316), 0.14, 0.055, 96)
    );
    const whiteArcMat = track(
      new THREE.MeshPhysicalMaterial({
        color: 0xf8fafc,
        emissive: 0x334155,
        emissiveIntensity: 0.22,
        roughness: 0.18,
        metalness: 0.2,
        clearcoat: 1.0,
        clearcoatRoughness: 0.08,
      })
    );
    const whiteSwoosh = new THREE.Mesh(whiteArcGeo, whiteArcMat);
    // Negative X rotation sweeps the bottom of the arc forward (+Z) in front of the globe
    whiteSwoosh.rotation.set(THREE.MathUtils.degToRad(-14), THREE.MathUtils.degToRad(4), THREE.MathUtils.degToRad(4));
    swooshesGroup.add(whiteSwoosh);

    const redArcGeo = track(
      buildTaperedArcRibbon(2.44, THREE.MathUtils.degToRad(-38), THREE.MathUtils.degToRad(98), 0.15, 0.06, 96)
    );
    const redArcMat = track(
      new THREE.MeshPhysicalMaterial({
        color: 0xe11d2e,
        emissive: 0x991b1b,
        emissiveIntensity: 0.48,
        roughness: 0.2,
        metalness: 0.25,
        clearcoat: 1.0,
        clearcoatRoughness: 0.08,
      })
    );
    const redSwoosh = new THREE.Mesh(redArcGeo, redArcMat);
    redSwoosh.rotation.set(THREE.MathUtils.degToRad(12), THREE.MathUtils.degToRad(-12), THREE.MathUtils.degToRad(-4));
    swooshesGroup.add(redSwoosh);

    // Glowing Crimson Broadcast Node locked directly to the bottom focal point of the white orbital arc
    const nodeGroup = new THREE.Group();
    const nodeCoreGeo = track(new THREE.SphereGeometry(0.12, 32, 32));
    const nodeCoreMat = track(
      new THREE.MeshPhysicalMaterial({
        color: 0xff1f2d,
        emissive: 0xe11d2e,
        emissiveIntensity: 1.35,
        roughness: 0.14,
        metalness: 0.1,
        clearcoat: 1.0,
      })
    );
    nodeGroup.add(new THREE.Mesh(nodeCoreGeo, nodeCoreMat));

    const nodeHaloGeo = track(new THREE.SphereGeometry(0.27, 24, 24));
    const nodeHaloMat = track(
      new THREE.ShaderMaterial({
        vertexShader: `
          varying vec3 vNormal;
          varying vec3 vViewPos;
          void main() {
            vNormal = normalize(normalMatrix * normal);
            vec4 mv = modelViewMatrix * vec4(position, 1.0);
            vViewPos = -mv.xyz;
            gl_Position = projectionMatrix * mv;
          }
        `,
        fragmentShader: `
          varying vec3 vNormal;
          varying vec3 vViewPos;
          void main() {
            float d = max(0.0, dot(normalize(vNormal), normalize(vViewPos)));
            float glow = pow(d, 2.2) * 0.95;
            gl_FragColor = vec4(vec3(1.0, 0.14, 0.18) * glow, glow);
          }
        `,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
      })
    );
    nodeGroup.add(new THREE.Mesh(nodeHaloGeo, nodeHaloMat));
    const nodeAngle = THREE.MathUtils.degToRad(266);
    nodeGroup.position.set(Math.cos(nodeAngle) * 2.38, Math.sin(nodeAngle) * 2.38, 0.02);
    whiteSwoosh.add(nodeGroup);

    // 8. Subtle Deep Space Starfield
    const starCount = 1100;
    const starPositions = new Float32Array(starCount * 3);
    const starColors = new Float32Array(starCount * 3);
    let starSeed = 9187;
    const srand = () => {
      starSeed = (starSeed * 16807) % 2147483647;
      return (starSeed - 1) / 2147483646;
    };
    for (let i = 0; i < starCount; i++) {
      const r = 16 + srand() * 24;
      const theta = srand() * Math.PI * 2;
      const phi = Math.acos(2 * srand() - 1);
      starPositions[i * 3] = r * Math.sin(phi) * Math.cos(theta);
      starPositions[i * 3 + 1] = r * Math.cos(phi);
      starPositions[i * 3 + 2] = r * Math.sin(phi) * Math.sin(theta);

      const tint = srand();
      starColors[i * 3] = 0.72 + tint * 0.28;
      starColors[i * 3 + 1] = 0.8 + tint * 0.2;
      starColors[i * 3 + 2] = 0.96;
    }
    const starGeo = track(new THREE.BufferGeometry());
    starGeo.setAttribute('position', new THREE.BufferAttribute(starPositions, 3));
    starGeo.setAttribute('color', new THREE.BufferAttribute(starColors, 3));
    const starMat = track(
      new THREE.PointsMaterial({
        size: 0.085,
        vertexColors: true,
        transparent: true,
        opacity: 0.65,
        depthWrite: false,
      })
    );
    const stars = new THREE.Points(starGeo, starMat);
    scene.add(stars);

    if (!isSoftwareGl) {
      renderer.compile(scene, camera);
    }

    // Handle WebGL context loss gracefully
    const handleContextLost = (e: Event) => {
      e.preventDefault();
    };
    const handleContextRestored = () => {
      renderer.render(scene, camera);
    };
    canvas.addEventListener('webglcontextlost', handleContextLost);
    canvas.addEventListener('webglcontextrestored', handleContextRestored);

    // Responsive resizing
    const handleResize = () => {
      if (!container) return;
      const w = container.clientWidth || window.innerWidth;
      const h = container.clientHeight || window.innerHeight;
      camera.aspect = w / h;
      const targetDist = w < 640 ? 8.1 : w < 1024 ? 7.2 : 6.65;
      if (Math.abs(camera.position.length() - targetDist) > 0.01) {
        camera.position.setLength(targetDist);
      }
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
      const pr = isSoftwareGl ? 1 : Math.min(window.devicePixelRatio || 1, 2);
      renderer.setPixelRatio(pr);
      dotMat.uniforms.uPixelRatio.value = pr;
    };
    const resizeObserver = new ResizeObserver(handleResize);
    resizeObserver.observe(container);

    // Animation loop with software-WebGL pacing via fenceSync
    let frameId = 0;
    let disposed = false;
    let lastTime = performance.now();
    let elapsed = 0;
    let userInteracting = false;

    const onControlStart = () => {
      userInteracting = true;
    };
    const onControlEnd = () => {
      userInteracting = false;
    };
    controls.addEventListener('start', onControlStart);
    controls.addEventListener('end', onControlEnd);

    const afterDraw = (cb: () => void) => {
      const gl = renderer.getContext() as WebGL2RenderingContext;
      if (!gl.fenceSync) {
        frameId = window.setTimeout(cb, 80);
        return;
      }
      const sync = gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0);
      gl.flush();
      const poll = () => {
        if (disposed) {
          if (sync) gl.deleteSync(sync);
          return;
        }
        const state = sync && gl.getSyncParameter(sync, gl.SYNC_STATUS);
        if (state === gl.UNSIGNALED) {
          frameId = window.setTimeout(poll, 5);
        } else {
          if (sync) gl.deleteSync(sync);
          frameId = window.setTimeout(cb, 80);
        }
      };
      frameId = window.setTimeout(poll, 5);
    };

    const tick = () => {
      if (disposed) return;
      const now = performance.now();
      const dt = Math.min((now - lastTime) * 0.001, 0.05);
      lastTime = now;

      if (!prefersReducedMotion) {
        elapsed += dt;
        // Gentle real-world axial rotation (pauses smoothly while user drags)
        if (!userInteracting) {
          earthSpinGroup.rotation.y += dt * 0.14;
        }
        cloudMesh.rotation.y += dt * 0.025;
        stars.rotation.y += dt * 0.008;

        // Subtle orbital swoosh float
        swooshesGroup.rotation.z = Math.sin(elapsed * 0.55) * 0.025;
        swooshesGroup.rotation.x = Math.cos(elapsed * 0.42) * 0.02;
        const pulseScale = 1 + Math.sin(elapsed * 2.6) * 0.06;
        nodeGroup.scale.setScalar(pulseScale);

        dotMat.uniforms.uTime.value = elapsed;
        for (let i = 0; i < arcUniformsList.length; i++) {
          arcUniformsList[i].uTime.value = elapsed + i * 0.85;
        }
      }

      controls.update();
      renderer.render(scene, camera);

      if (prefersReducedMotion && !userInteracting) {
        return;
      }

      if (isSoftwareGl) {
        afterDraw(tick);
      } else {
        frameId = requestAnimationFrame(tick);
      }
    };

    // If reduced motion is requested, still re-render when the user drags
    const onReducedMotionChange = () => {
      if (prefersReducedMotion) {
        renderer.render(scene, camera);
      }
    };
    if (prefersReducedMotion) {
      controls.addEventListener('change', onReducedMotionChange);
    }

    tick();

    return () => {
      disposed = true;
      cancelAnimationFrame(frameId);
      clearTimeout(frameId);
      resizeObserver.disconnect();
      controls.removeEventListener('start', onControlStart);
      controls.removeEventListener('end', onControlEnd);
      if (prefersReducedMotion) {
        controls.removeEventListener('change', onReducedMotionChange);
      }
      canvas.removeEventListener('webglcontextlost', handleContextLost);
      canvas.removeEventListener('webglcontextrestored', handleContextRestored);
      controls.dispose();
      for (const item of disposables) {
        item.dispose();
      }
      renderer.dispose();
      if (canvas.parentNode === container) {
        container.removeChild(canvas);
      }
    };
  }, []);

  return <div ref={containerRef} className={className} aria-label="Interactive 3D Earth broadcast globe" />;
}
