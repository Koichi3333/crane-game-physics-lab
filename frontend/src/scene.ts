/** Three.js view of one stage: loads the exported GLB and applies physics poses. */
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { mjToGltfQuat, mjToGltfVec } from "./coords";
import type { Contact, Pose } from "./interp";

export interface ManifestBody {
  id: string;
  node: string;
  origin_offset: number[];
  visual_nodes: string[];
  collision_nodes: string[];
  kind?: string;
}

/** A plush kind the client clones for a plush dropped in at run time. */
export interface PrizeTemplate {
  kind: string;
  node: string;
  visual_nodes: string[];
}

export interface Manifest {
  format_version: number;
  scene: { name: string; version: number };
  units: string;
  assets: { visual: string; collision: string };
  static_node: string;
  bodies: ManifestBody[];
  stretch: { node: string; from_body: string; to_body: string; unit_length: number }[];
  collision_geoms: { node: string; geom: string; body: string }[];
  /** static visual nodes that move with a tunable geom (bar gap) */
  static_follow?: { node: string; geom: string }[];
  prize_templates?: PrizeTemplate[];
}

/** Force arrows: metres of arrow per newton, and the longest arrow drawn. */
export const FORCE_SCALE = 0.04;
const MAX_ARROW = 0.3;
const MAX_CONTACTS = 48;

export type CameraView = "front" | "side" | "top" | "free";

/** Camera presets in MuJoCo coordinates (metres): [eye, target]. */
const VIEWS: Record<Exclude<CameraView, "free">, [number[], number[]]> = {
  front: [[0, -2.15, 0.5], [0, 0, 0.32]],
  side: [[2.0, -0.15, 0.55], [0, 0, 0.32]],
  top: [[0, -0.02, 1.95], [0, 0, 0.3]],
};

export class StageView {
  readonly renderer: THREE.WebGLRenderer;
  readonly scene = new THREE.Scene();
  readonly camera = new THREE.PerspectiveCamera(38, 1, 0.02, 20);
  private controls: OrbitControls;
  private visual?: THREE.Object3D;
  private collision?: THREE.Object3D;
  private bodyNodes = new Map<string, THREE.Object3D[]>();
  private stretch: { node: THREE.Object3D; from: string; to: string; unit: number }[] = [];
  /** nodes that follow a static geom, with their exported positions */
  private followers = new Map<string, { node: THREE.Object3D; base: THREE.Vector3 }[]>();
  private overlay = new THREE.Group();
  private arrows: THREE.ArrowHelper[] = [];
  private points: THREE.Mesh[] = [];
  private comMarkers = new Map<string, THREE.Mesh>();
  /** template roots per plush kind (hidden), and the clones made from them */
  private templates = new Map<string, { vis: THREE.Object3D; col?: THREE.Object3D }>();
  private clones = new Map<string, THREE.Object3D[]>();
  private readonly raycaster = new THREE.Raycaster();
  view: CameraView = "front";

  constructor(private readonly container: HTMLElement) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 0.95;
    container.appendChild(this.renderer.domElement);

    const pmrem = new THREE.PMREMGenerator(this.renderer);
    this.scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    this.scene.background = new THREE.Color(0x3a3e46);
    this.scene.add(new THREE.HemisphereLight(0xffffff, 0x445566, 0.6));
    const key = new THREE.DirectionalLight(0xffffff, 1.2);
    key.position.set(1.2, 2.5, 1.8);
    this.scene.add(key);

    this.overlay.renderOrder = 10;
    this.scene.add(this.overlay);
    const pointGeo = new THREE.SphereGeometry(0.005, 10, 8);
    const pointMat = new THREE.MeshBasicMaterial({ color: 0xff3355, depthTest: false });
    for (let i = 0; i < MAX_CONTACTS; i++) {
      const arrow = new THREE.ArrowHelper(new THREE.Vector3(0, 1, 0), new THREE.Vector3(), 0.1, 0xffd21f);
      for (const m of [arrow.line.material, arrow.cone.material] as THREE.Material[]) m.depthTest = false;
      arrow.renderOrder = 10;
      const pt = new THREE.Mesh(pointGeo, pointMat);
      pt.renderOrder = 11;
      arrow.visible = pt.visible = false;
      this.arrows.push(arrow);
      this.points.push(pt);
      this.overlay.add(arrow, pt);
    }

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.minDistance = 0.4;
    this.controls.maxDistance = 5;
    this.setView("front");
    new ResizeObserver(() => this.resize()).observe(container);
    this.resize();
  }

  async load(baseUrl: string, manifest: Manifest): Promise<void> {
    const loader = new GLTFLoader();
    const [vis, col] = await Promise.all([
      loader.loadAsync(`${baseUrl}/${manifest.assets.visual}`),
      loader.loadAsync(`${baseUrl}/${manifest.assets.collision}`),
    ]);
    if (this.visual) this.scene.remove(this.visual);
    if (this.collision) this.scene.remove(this.collision);
    this.visual = vis.scene;
    this.collision = col.scene;
    this.visual.traverse((o) => {
      const mesh = o as THREE.Mesh;
      if (!mesh.isMesh) return;
      for (const m of Array.isArray(mesh.material) ? mesh.material : [mesh.material]) {
        if (m.transparent) {
          m.depthWrite = false; // glass must not hide what is behind it
          mesh.renderOrder = 1;
        }
      }
    });
    const wire = new THREE.MeshBasicMaterial({ color: 0x33ff88, wireframe: true, transparent: true, opacity: 0.6 });
    this.collision.traverse((o) => {
      const mesh = o as THREE.Mesh;
      if (mesh.isMesh) mesh.material = wire;
    });
    this.collision.visible = false;
    this.scene.add(this.visual, this.collision);

    this.templates.clear();
    this.clones.clear();
    for (const t of manifest.prize_templates ?? []) {
      const vis = this.visual.getObjectByName(t.node);
      const col = this.collision.getObjectByName(t.node);
      if (!vis) continue;
      vis.visible = false;
      if (col) col.visible = false;
      this.templates.set(t.kind, { vis, col });
    }

    this.bodyNodes.clear();
    for (const b of manifest.bodies) {
      const nodes = [this.visual, this.collision]
        .map((root) => root.getObjectByName(b.node))
        .filter((n): n is THREE.Object3D => !!n);
      if (!nodes.length) throw new Error(`manifest body ${b.id}: node ${b.node} missing from the GLB`);
      this.bodyNodes.set(b.id, nodes);
    }
    this.followers.clear();
    for (const g of manifest.collision_geoms) {
      if (g.body !== "world") continue;
      const n = this.collision.getObjectByName(g.node);
      if (n) this.followers.set(g.geom, [{ node: n, base: n.position.clone() }]);
    }
    for (const f of manifest.static_follow ?? []) {
      const n = this.visual.getObjectByName(f.node);
      if (n) this.followers.get(f.geom)?.push({ node: n, base: n.position.clone() });
    }
    for (const m of this.comMarkers.values()) this.overlay.remove(m);
    this.comMarkers.clear();
    this.setContacts(undefined);
    this.stretch = manifest.stretch
      .map((s) => ({ node: this.visual!.getObjectByName(s.node)!, from: s.from_body, to: s.to_body, unit: s.unit_length }))
      .filter((s) => !!s.node);
  }

  /**
   * Make sure every plush in the machine has nodes: a plush dropped in at run
   * time is not in the exported scene, so it is cloned from its kind's
   * template. Clones of plush that are gone (stage reset) are removed.
   */
  syncPrizes(kinds: Record<string, string>): void {
    for (const [id, nodes] of this.clones) {
      if (kinds[id]) continue;
      for (const n of nodes) n.removeFromParent();
      this.clones.delete(id);
      this.bodyNodes.delete(id);
    }
    for (const [id, kind] of Object.entries(kinds)) {
      if (this.bodyNodes.has(id)) continue;
      const t = this.templates.get(kind);
      if (!t || !this.visual) continue;
      const nodes: THREE.Object3D[] = [];
      const vis = t.vis.clone(true);
      vis.name = `CLONE_${id}`;
      vis.visible = true;
      this.visual.add(vis);
      nodes.push(vis);
      if (t.col && this.collision) {
        const col = t.col.clone(true);
        col.visible = true;
        this.collision.add(col);
        nodes.push(col);
      }
      this.clones.set(id, nodes);
      this.bodyNodes.set(id, nodes);
    }
  }

  /** MuJoCo (x, y) where a click hits the horizontal plane at height ``zMj``. */
  pickPlane(clientX: number, clientY: number, zMj: number): [number, number] | undefined {
    this.aim(clientX, clientY);
    const plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), -zMj); // glTF Y is MuJoCo Z
    const hit = this.raycaster.ray.intersectPlane(plane, new THREE.Vector3());
    return hit ? [hit.x, -hit.z] : undefined;
  }

  /**
   * MuJoCo (x, y) of the first opaque, visible surface under a click (a plush on
   * a heap, the deck), so a plush dropped there lands on what was clicked.
   * Glass and other see-through parts are skipped. Falls back to the plane at ``zMj``.
   */
  pickSurface(clientX: number, clientY: number, zMj: number): [number, number] | undefined {
    if (this.visual) {
      this.aim(clientX, clientY);
      for (const hit of this.raycaster.intersectObject(this.visual, true)) {
        if (isShown(hit.object) && isOpaque(hit.object)) return [hit.point.x, -hit.point.z];
      }
    }
    return this.pickPlane(clientX, clientY, zMj);
  }

  private aim(clientX: number, clientY: number): void {
    const rect = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(((clientX - rect.left) / rect.width) * 2 - 1, -((clientY - rect.top) / rect.height) * 2 + 1);
    this.raycaster.setFromCamera(ndc, this.camera);
  }

  applyPoses(poses: Map<string, Pose>): void {
    for (const [id, pose] of poses) {
      const nodes = this.bodyNodes.get(id);
      if (!nodes) continue;
      const p = mjToGltfVec(pose.pos);
      const q = mjToGltfQuat(pose.quat);
      for (const n of nodes) {
        n.position.set(p[0], p[1], p[2]);
        n.quaternion.set(q[0], q[1], q[2], q[3]);
      }
    }
    for (const s of this.stretch) {
      const a = poses.get(s.from);
      const b = poses.get(s.to);
      if (a && b) s.node.scale.set(1, Math.max(1e-3, (a.pos[2] - b.pos[2]) / s.unit), 1);
    }
  }

  /** Move static geoms (and the visuals that follow them) by MuJoCo-frame offsets. */
  setGeomOffsets(offsets: Record<string, number[]> | undefined): void {
    for (const [geom, nodes] of this.followers) {
      const d = mjToGltfVec(offsets?.[geom] ?? [0, 0, 0]);
      for (const { node, base } of nodes) node.position.set(base.x + d[0], base.y + d[1], base.z + d[2]);
    }
  }

  /** Contact points and force arrows (experiment view); undefined hides them. */
  setContacts(contacts: Contact[] | undefined): void {
    const list = contacts ?? [];
    for (let i = 0; i < this.arrows.length; i++) {
      const c = list[i];
      const arrow = this.arrows[i];
      const pt = this.points[i];
      if (!c) {
        arrow.visible = pt.visible = false;
        continue;
      }
      const p = mjToGltfVec(c.pos);
      const f = new THREE.Vector3(...mjToGltfVec(c.force));
      const len = Math.min(MAX_ARROW, f.length() * FORCE_SCALE);
      pt.position.set(p[0], p[1], p[2]);
      pt.visible = true;
      arrow.visible = len > 0.004;
      if (arrow.visible) {
        arrow.position.set(p[0], p[1], p[2]);
        arrow.setDirection(f.normalize());
        arrow.setLength(len, Math.min(0.02, len * 0.35), Math.min(0.012, len * 0.2));
      }
    }
  }

  /** Centre-of-mass markers per prize (experiment view); undefined hides them. */
  setCentresOfMass(com: Record<string, number[]> | undefined): void {
    for (const [id, m] of this.comMarkers) m.visible = !!com?.[id];
    for (const [id, pos] of Object.entries(com ?? {})) {
      let m = this.comMarkers.get(id);
      if (!m) {
        m = new THREE.Mesh(
          new THREE.SphereGeometry(0.009, 16, 12),
          new THREE.MeshBasicMaterial({ color: 0x1fb6ff, depthTest: false }),
        );
        m.renderOrder = 12;
        this.overlay.add(m);
        this.comMarkers.set(id, m);
      }
      m.position.set(...mjToGltfVec(pos));
      m.visible = true;
    }
  }

  setCollisionVisible(on: boolean): void {
    if (this.collision) this.collision.visible = on;
  }

  setView(view: CameraView): void {
    this.view = view;
    this.controls.enabled = view === "free";
    if (view === "free") return;
    const [eye, target] = VIEWS[view];
    this.camera.position.set(...mjToGltfVec(eye));
    this.controls.target.set(...mjToGltfVec(target));
    this.camera.lookAt(this.controls.target);
    this.controls.update();
  }

  resize(): void {
    const w = this.container.clientWidth || 1;
    const h = this.container.clientHeight || 1;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  render(): void {
    if (this.view === "free") this.controls.update();
    this.renderer.render(this.scene, this.camera);
  }
}

/** The raycaster ignores visibility: an object counts only if it and all its parents are visible. */
function isShown(obj: THREE.Object3D | null): boolean {
  for (let o = obj; o; o = o.parent) if (!o.visible) return false;
  return true;
}

function isOpaque(obj: THREE.Object3D): boolean {
  const m = (obj as THREE.Mesh).material as THREE.Material | THREE.Material[] | undefined;
  if (!m) return false;
  return (Array.isArray(m) ? m : [m]).every((x) => !x.transparent || x.opacity >= 0.6);
}
