import { DirectionalLight, EdgesGeometry, Group, HemisphereLight, IcosahedronGeometry, LineBasicMaterial,
  LineSegments, Mesh, MeshBasicMaterial, MeshPhongMaterial, OctahedronGeometry, PerspectiveCamera, Scene,
  TorusGeometry, WebGLRenderer } from 'three'

export function mountOrbit(element: HTMLDivElement) {
  let renderer: WebGLRenderer
  try { renderer = new WebGLRenderer({ alpha: true, antialias: true }) }
  catch { return }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.75))
  element.appendChild(renderer.domElement)

  const scene = new Scene()
  const camera = new PerspectiveCamera(34, 1, 0.1, 30)
  camera.position.set(0, 0, 7.4)
  const model = new Group()
  scene.add(model)
  scene.add(new HemisphereLight(0xd7f0ff, 0x24265a, 1.65))
  const key = new DirectionalLight(0xb0ffe8, 2.8)
  key.position.set(-3, 4, 5)
  const rim = new DirectionalLight(0x8e7bff, 3.3)
  rim.position.set(4, -2, -3)
  scene.add(key, rim)

  const geometries: { dispose: () => void }[] = []
  const materials: { dispose: () => void }[] = []
  const core = new IcosahedronGeometry(1.02, 0)
  const facets = new MeshPhongMaterial({ color: 0x889efa, flatShading: true, shininess: 85, specular: 0xc8fff2 })
  geometries.push(core)
  materials.push(facets)
  const gem = new Mesh(core, facets)
  const edgeGeometry = new EdgesGeometry(core)
  const edgeMaterial = new LineBasicMaterial({ color: 0xe2f6ff, transparent: true, opacity: 0.45 })
  gem.add(new LineSegments(edgeGeometry, edgeMaterial))
  geometries.push(edgeGeometry)
  materials.push(edgeMaterial)
  model.add(gem)

  const satelliteGeometry = new OctahedronGeometry(0.105)
  const satelliteMaterial = new MeshBasicMaterial({ color: 0xb0ffe0 })
  geometries.push(satelliteGeometry)
  materials.push(satelliteMaterial)
  const orbits = [
    { radius: 1.44, tilt: 0.85, heading: 0.22, phase: 0.5, color: 0x9effdc },
    { radius: 1.72, tilt: -0.64, heading: 1.1, phase: 2.7, color: 0xbfadff },
    { radius: 2.03, tilt: 0.55, heading: -0.55, phase: 4.3, color: 0x7185d1 },
  ].map(({ radius, tilt, heading, phase, color }) => {
    const path = new Group()
    path.rotation.set(tilt, heading, -0.35)
    const geometry = new TorusGeometry(radius, 0.011, 8, 100)
    const material = new MeshBasicMaterial({ color, transparent: true, opacity: 0.78 })
    geometries.push(geometry)
    materials.push(material)
    const satellite = new Mesh(satelliteGeometry, satelliteMaterial)
    path.add(new Mesh(geometry, material), satellite)
    model.add(path)
    return { radius, satellite, phase }
  })

  const motion = window.matchMedia('(prefers-reduced-motion: reduce)')
  let frame = 0
  let inView = true
  let pointerX = 0
  let pointerY = 0
  const started = performance.now()
  function render(time: number) {
    const elapsed = motion.matches ? 0 : (time - started) / 1000
    model.rotation.x = 0.24 + pointerY * 0.19
    model.rotation.y = -0.18 + pointerX * 0.24
    gem.rotation.set(0.29 + elapsed * 0.16, elapsed * 0.32, -0.19)
    for (const [index, orbit] of orbits.entries()) {
      const angle = orbit.phase + elapsed * (0.49 - index * 0.08)
      orbit.satellite.position.set(orbit.radius * Math.cos(angle), orbit.radius * Math.sin(angle), 0)
    }
    renderer.render(scene, camera)
  }
  function loop(time: number) {
    render(time)
    frame = requestAnimationFrame(loop)
  }
  function updateMotion() {
    cancelAnimationFrame(frame)
    render(performance.now())
    if (!motion.matches && inView) frame = requestAnimationFrame(loop)
  }
  function resize() {
    const { width, height } = element.getBoundingClientRect()
    if (!width || !height) return
    camera.aspect = width / height
    camera.position.z = camera.aspect < 1 ? 7.4 / camera.aspect : 7.4
    camera.updateProjectionMatrix()
    renderer.setSize(width, height, false)
    render(performance.now())
  }
  function point(event: PointerEvent) {
    if (event.pointerType === 'touch' || motion.matches) return
    const bounds = element.getBoundingClientRect()
    pointerX = (event.clientX - bounds.left) / bounds.width * 2 - 1
    pointerY = (event.clientY - bounds.top) / bounds.height * 2 - 1
  }
  function resetPointer() { pointerX = 0; pointerY = 0 }

  const observer = new ResizeObserver(resize)
  observer.observe(element)
  const visibility = new IntersectionObserver(([entry]) => {
    inView = entry.isIntersecting
    updateMotion()
  })
  visibility.observe(element)
  element.addEventListener('pointermove', point)
  element.addEventListener('pointerleave', resetPointer)
  motion.addEventListener('change', updateMotion)
  resize()
  updateMotion()
  return () => {
    cancelAnimationFrame(frame)
    observer.disconnect()
    visibility.disconnect()
    element.removeEventListener('pointermove', point)
    element.removeEventListener('pointerleave', resetPointer)
    motion.removeEventListener('change', updateMotion)
    geometries.forEach(geometry => geometry.dispose())
    materials.forEach(material => material.dispose())
    renderer.dispose()
    renderer.forceContextLoss()
    renderer.domElement.remove()
  }
}
