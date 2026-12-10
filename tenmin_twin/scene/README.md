# Scene

`mujoco_scene.xml` is the packing cell exported from Cyberwave with `cw_export_mujoco_scene`
(manifest generated 2026-12-05). It contains the SO-101 arm, the overhead camera, the four SKU cubes,
the QC scan pad, the tote, the reject bin and the dark-store dressing. Everything except the arm is
built from primitives.

**Arm meshes are not committed.** The 13 SO-101 STL files are byte-identical to
[TheRobotStudio/SO-ARM100](https://github.com/TheRobotStudio/SO-ARM100) (Apache-2.0),
`Simulation/SO101/assets` at commit `141aea7`. Fetch and checksum-verify them with:

```bash
./tenmin_twin/scene/fetch_assets.sh
```

**One change from the raw export:** the camera housing mesh (`Generic11.stl`, from Cyberwave's
standard-cam, licence not stated) is replaced by a box with the same bounding box and pose. The
camera body declares its own inertia, so mass is unchanged. I re-ran a 4-pick order with a decoy on
both versions: every QC evidence frame was pixel-identical and every verdict and physics outcome
matched.

`simulation_policy_manifest.json` is the export's metadata, kept for provenance.
