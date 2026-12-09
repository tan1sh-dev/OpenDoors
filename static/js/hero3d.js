/**
 * Interactive 3D Hero Scene using Three.js (ESM) + Pointer Parallax for Layered 3D Cards.
 * Features translucent glass spheres, glowing electric blue/cyan/purple orbs,
 * metallic geometric polyhedra, and subtle particle depth.
 */

export async function initHero3D() {
  const canvas = document.getElementById('hero-3d-canvas');
  const stage = document.getElementById('hero-3d-stage');
  if (!canvas || !stage) return;

  const prefersReduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // Pointer parallax for floating 3D DOM cards
  const floatCards = stage.querySelectorAll('.float-3d-card');
  let targetX = 0;
  let targetY = 0;
  let currentX = 0;
  let currentY = 0;

  stage.addEventListener('pointermove', (e) => {
    const rect = stage.getBoundingClientRect();
    targetX = ((e.clientX - rect.left) / rect.width - 0.5) * 2;
    targetY = ((e.clientY - rect.top) / rect.height - 0.5) * 2;
    if (!prefersReduced) {
      floatCards.forEach((card, idx) => {
        const depth = (idx + 1) * 7;
        card.style.transform = `translate3d(${targetX * depth}px, ${targetY * depth}px, 28px) rotateY(${targetX * 4}deg) rotateX(${-targetY * 4}deg)`;
      });
    }
  });

  stage.addEventListener('pointerleave', () => {
    targetX = 0;
    targetY = 0;
    floatCards.forEach((card) => {
      card.style.transform = '';
    });
  });

  try {
    const THREE = await import('https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js');

    const scene = new THREE.Scene();
    const width = stage.clientWidth || 520;
    const height = stage.clientHeight || 520;
    const camera = new THREE.PerspectiveCamera(42, width / height, 0.1, 100);
    camera.position.set(0, 0, 7.6);

    const renderer = new THREE.WebGLRenderer({
      canvas,
      alpha: true,
      antialias: true,
      powerPreference: 'high-performance',
    });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(width, height, false);

    // Lighting
    scene.add(new THREE.AmbientLight(0xdbeafe, 0.9));
    const keyLight = new THREE.PointLight(0x526bff, 3.2, 25);
    keyLight.position.set(3.5, 3.2, 4.5);
    scene.add(keyLight);

    const cyanLight = new THREE.PointLight(0x40d9ff, 2.6, 20);
    cyanLight.position.set(-4, -2.2, 3.5);
    scene.add(cyanLight);

    const purpleLight = new THREE.PointLight(0x9b7bff, 2.4, 20);
    purpleLight.position.set(0, 4, -2);
    scene.add(purpleLight);

    const group = new THREE.Group();
    scene.add(group);

    // 1. Central Translucent Glass Sphere
    const glassGeo = new THREE.SphereGeometry(1.38, 48, 48);
    const glassMat = new THREE.MeshPhysicalMaterial({
      color: 0xa5b4fc,
      metalness: 0.08,
      roughness: 0.08,
      transparent: true,
      opacity: 0.34,
      clearcoat: 1.0,
      clearcoatRoughness: 0.06,
      reflectivity: 0.95,
    });
    const centralGlass = new THREE.Mesh(glassGeo, glassMat);
    group.add(centralGlass);

    // 2. Inner Metallic TorusKnot Core
    const knotGeo = new THREE.TorusKnotGeometry(0.68, 0.19, 120, 24);
    const knotMat = new THREE.MeshStandardMaterial({
      color: 0x526bff,
      metalness: 0.85,
      roughness: 0.18,
      emissive: 0x1e2b6b,
      emissiveIntensity: 0.45,
    });
    const knot = new THREE.Mesh(knotGeo, knotMat);
    group.add(knot);

    // 3. Orbiting Glass & Glowing Orbs
    const orbSpecs = [
      { radius: 0.34, pos: [2.1, 1.3, 0.4], color: 0x40d9ff, emissive: 0x147a99, glass: false },
      { radius: 0.28, pos: [-2.0, -1.1, 0.9], color: 0x9b7bff, emissive: 0x4c2ea8, glass: false },
      { radius: 0.48, pos: [1.85, -1.45, -0.5], color: 0xc7d2fe, emissive: 0x000000, glass: true },
      { radius: 0.24, pos: [-1.7, 1.55, -0.6], color: 0x526bff, emissive: 0x283aa8, glass: false },
    ];

    const orbs = orbSpecs.map((spec) => {
      const mat = spec.glass
        ? new THREE.MeshPhysicalMaterial({
            color: spec.color,
            roughness: 0.1,
            metalness: 0.1,
            transparent: true,
            opacity: 0.45,
            clearcoat: 1.0,
          })
        : new THREE.MeshStandardMaterial({
            color: spec.color,
            emissive: spec.emissive,
            emissiveIntensity: 0.85,
            metalness: 0.35,
            roughness: 0.2,
          });
      const mesh = new THREE.Mesh(new THREE.SphereGeometry(spec.radius, 32, 32), mat);
      mesh.position.set(...spec.pos);
      mesh.userData.basePos = new THREE.Vector3(...spec.pos);
      group.add(mesh);
      return mesh;
    });

    // 4. Floating Geometric Metallic Polyhedra
    const ico = new THREE.Mesh(
      new THREE.IcosahedronGeometry(0.42, 0),
      new THREE.MeshStandardMaterial({
        color: 0xe2e8f0,
        metalness: 0.92,
        roughness: 0.14,
      })
    );
    ico.position.set(-2.25, 0.3, -0.4);
    group.add(ico);

    const oct = new THREE.Mesh(
      new THREE.OctahedronGeometry(0.36, 0),
      new THREE.MeshStandardMaterial({
        color: 0x40d9ff,
        metalness: 0.78,
        roughness: 0.2,
        emissive: 0x0c4a6e,
        emissiveIntensity: 0.35,
      })
    );
    oct.position.set(2.35, -0.15, 0.5);
    group.add(oct);

    // 5. Orbital Glass Ring
    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(2.15, 0.025, 16, 100),
      new THREE.MeshStandardMaterial({
        color: 0x9b7bff,
        emissive: 0x3b2880,
        emissiveIntensity: 0.5,
        metalness: 0.7,
        roughness: 0.25,
      })
    );
    ring.rotation.x = Math.PI * 0.38;
    ring.rotation.y = Math.PI * 0.16;
    group.add(ring);

    // 6. Subtle Particle Field
    const particleCount = 110;
    const positions = new Float32Array(particleCount * 3);
    for (let i = 0; i < particleCount; i++) {
      positions[i * 3] = (Math.random() - 0.5) * 9.5;
      positions[i * 3 + 1] = (Math.random() - 0.5) * 7.5;
      positions[i * 3 + 2] = (Math.random() - 0.5) * 6.0;
    }
    const particleGeo = new THREE.BufferGeometry();
    particleGeo.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    const particles = new THREE.Points(
      particleGeo,
      new THREE.PointsMaterial({
        color: 0x93c5fd,
        size: 0.045,
        transparent: true,
        opacity: 0.72,
      })
    );
    scene.add(particles);

    const onResize = () => {
      const w = stage.clientWidth || 520;
      const h = stage.clientHeight || 520;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h, false);
    };
    window.addEventListener('resize', onResize);

    const clock = new THREE.Clock();
    const renderFrame = () => {
      const t = clock.getElapsedTime();
      currentX += (targetX - currentX) * 0.06;
      currentY += (targetY - currentY) * 0.06;

      if (!prefersReduced) {
        knot.rotation.x = t * 0.38;
        knot.rotation.y = t * 0.52;
        centralGlass.rotation.y = -t * 0.15;
        ico.rotation.x = t * 0.45;
        ico.rotation.y = t * 0.35;
        oct.rotation.z = t * 0.5;
        ring.rotation.z = t * 0.18;
        particles.rotation.y = t * 0.03;

        orbs.forEach((orb, idx) => {
          const base = orb.userData.basePos;
          orb.position.y = base.y + Math.sin(t * 1.1 + idx * 1.4) * 0.22;
          orb.position.x = base.x + Math.cos(t * 0.8 + idx) * 0.12;
        });
      }

      group.rotation.y = currentX * 0.28;
      group.rotation.x = -currentY * 0.2;

      renderer.render(scene, camera);
      if (!prefersReduced) {
        requestAnimationFrame(renderFrame);
      }
    };
    renderFrame();
  } catch (err) {
    // Graceful fallback if offline / WebGL blocked
    console.warn('3D WebGL fallback active:', err);
  }
}
