/** Three.js view of one stage: loads the exported GLB and applies physics poses. */
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { mjToGltfQuat, mjToGltfVec } from "./coords";
import type { Pose } from "./interp";

export interface ManifestBody {
  id: string;
  node: string;
  origin_offset: number[];
  visual_nodes: string[];
  collision_nodes: string[];
}

export interface Manifest {
  format_version: number;
  scene: { name: string; version: number };
  units: string;
  assets: { visual: string; collision: string };
  static_node: string;
  bodies: ManifestBody[];
  stretch: { node: string; from_body: string; to_body: string; unit_length: number }[];
}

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

    this.bodyNodes.clear();
    for (const b of manifest.bodies) {
      const nodes = [this.visual, this.collision]
        .map((root) => root.getObjectByName(b.node))
        .filter((n): n is THREE.Object3D => !!n);
      if (!nodes.length) throw new Error(`manifest body ${b.id}: node ${b.node} missing from the GLB`);
      this.bodyNodes.set(b.id, nodes);
    }
    this.stretch = manifest.stretch
      .map((s) => ({ node: this.visual!.getObjectByName(s.node)!, from: s.from_body, to: s.to_body, unit: s.unit_length }))
      .filter((s) => !!s.node);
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
