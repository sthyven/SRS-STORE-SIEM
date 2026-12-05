// Rotating 3D Umbrella emblem for the storefront hero.
// three.js is vendored locally (no CDN at runtime) so the page stays offline-safe.
import * as THREE from './vendor/three.module.min.js';

const mount = document.querySelector('[data-hero-3d]');
const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');

if (mount) {
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true, powerPreference: 'low-power' });
  } catch (error) {
    renderer = null; // No WebGL: the static emblem stays visible.
  }

  if (renderer) {
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.domElement.setAttribute('aria-hidden', 'true');
    mount.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(34, 1, 0.1, 40);
    camera.position.set(0, 0.35, 6.4);

    const rig = new THREE.Group();
    rig.rotation.set(-0.34, 0.2, 0.12);
    scene.add(rig);

    const emblem = new THREE.Group();
    rig.add(emblem);

    const red = new THREE.MeshStandardMaterial({ color: 0xb3122c, roughness: 0.42, metalness: 0.18, emissive: 0x2a0308 });
    const bone = new THREE.MeshStandardMaterial({ color: 0xf4e9ea, roughness: 0.55, metalness: 0.05 });
    const edge = new THREE.MeshStandardMaterial({ color: 0x2a0a10, roughness: 0.6, metalness: 0.4 });

    // Eight wedges of a top-down umbrella canopy, like the store emblem.
    const wedge = new THREE.CircleGeometry(1.9, 8, Math.PI / 8, Math.PI / 4);
    const edgeGeometry = new THREE.RingGeometry(1.88, 1.98, 64);
    for (let index = 0; index < 8; index += 1) {
      const material = index % 2 === 0 ? red : bone;
      const mesh = new THREE.Mesh(wedge, material);
      mesh.rotation.z = (index * Math.PI) / 4;
      mesh.position.z = (index % 2 === 0 ? 1 : 0) * 0.055;
      emblem.add(mesh);
    }
    const rim = new THREE.Mesh(edgeGeometry, edge);
    rim.position.z = 0.09;
    emblem.add(rim);

    const hub = new THREE.Mesh(new THREE.CircleGeometry(0.2, 32), edge);
    hub.position.z = 0.1;
    emblem.add(hub);

    const halo = new THREE.Mesh(
      new THREE.RingGeometry(2.05, 2.1, 96),
      new THREE.MeshBasicMaterial({ color: 0xff3b57, transparent: true, opacity: 0.35, side: THREE.DoubleSide }),
    );
    halo.position.z = -0.05;
    rig.add(halo);

    scene.add(new THREE.AmbientLight(0xffd9dd, 1.15));
    const key = new THREE.DirectionalLight(0xffffff, 2.6);
    key.position.set(3.4, 4.2, 5);
    scene.add(key);
    const rimLight = new THREE.DirectionalLight(0xff2440, 3.2);
    rimLight.position.set(-4, -2.4, 2.4);
    scene.add(rimLight);

    const pointer = { x: 0, y: 0 };
    const target = { x: 0, y: 0 };
    const onPointer = (event) => {
      const box = mount.getBoundingClientRect();
      target.x = ((event.clientX - box.left) / box.width - 0.5) * 0.6;
      target.y = ((event.clientY - box.top) / box.height - 0.5) * 0.45;
    };
    window.addEventListener('pointermove', onPointer, { passive: true });

    const size = () => {
      const box = mount.getBoundingClientRect();
      if (!box.width || !box.height) return;
      renderer.setSize(box.width, box.height, false);
      camera.aspect = box.width / box.height;
      camera.updateProjectionMatrix();
    };
    const observer = new ResizeObserver(size);
    observer.observe(mount);
    size();

    let frame = 0;
    let visible = true;
    const clock = new THREE.Clock();
    const render = () => {
      frame = requestAnimationFrame(render);
      if (!visible) return;
      const delta = Math.min(clock.getDelta(), 0.05);
      pointer.x += (target.x - pointer.x) * 0.05;
      pointer.y += (target.y - pointer.y) * 0.05;
      if (!reduced.matches) {
        emblem.rotation.z += delta * 0.22;
        halo.rotation.z -= delta * 0.3;
        rig.position.y = Math.sin(performance.now() * 0.0006) * 0.08;
      }
      rig.rotation.x = -0.34 + pointer.y;
      rig.rotation.y = 0.2 + pointer.x;
      renderer.render(scene, camera);
    };
    render();

    document.addEventListener('visibilitychange', () => { visible = !document.hidden; });
    reduced.addEventListener('change', () => { emblem.rotation.z = 0; });
    window.addEventListener('pagehide', () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      window.removeEventListener('pointermove', onPointer);
      renderer.dispose();
    }, { once: true });
    mount.dataset.ready = 'true';
  }
}